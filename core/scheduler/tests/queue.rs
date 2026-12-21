use std::sync::{
    Arc, Mutex,
    atomic::{AtomicUsize, Ordering::SeqCst},
};
use tokio::sync::{Semaphore, watch};
use tokio::time::{Duration, timeout};
use zeekagent_scheduler::{Changes, Fault, Queue, drive};

struct Notices(watch::Receiver<u32>);
impl Changes for Notices {
    type Error = ();
    async fn changed(&mut self) -> Result<(), ()> {
        self.0.changed().await.map_err(|_| ())
    }
}

struct QueueTest {
    notices: watch::Sender<u32>,
    entries: Mutex<Vec<u32>>,
    running: AtomicUsize,
    peak: AtomicUsize,
    scans: AtomicUsize,
    entered: Semaphore,
    exited: Semaphore,
    releases: Semaphore,
}
impl QueueTest {
    fn empty() -> Arc<Self> {
        Arc::new(Self {
            notices: watch::channel(0).0,
            entries: Mutex::new(vec![]),
            running: AtomicUsize::new(0),
            peak: AtomicUsize::new(0),
            scans: AtomicUsize::new(0),
            entered: Semaphore::new(0),
            exited: Semaphore::new(0),
            releases: Semaphore::new(0),
        })
    }
    fn enqueue(&self, values: impl IntoIterator<Item = u32>) {
        self.entries.lock().unwrap().extend(values);
        self.notices.send_modify(|v| *v += 1);
    }
}

impl Queue for QueueTest {
    type Work = u32;
    type Error = ();
    type Cursor = Notices;
    fn capacity(&self) -> usize {
        3
    }
    fn subscribe(&self) -> Notices {
        Notices(self.notices.subscribe())
    }
    async fn claim(&self, free: usize) -> Result<Vec<u32>, ()> {
        self.scans.fetch_add(1, SeqCst);
        let mut lock = self.entries.lock().unwrap();
        let n = free.min(lock.len());
        Ok(lock.drain(..n).collect())
    }
    async fn execute(&self, item: u32, mut stop: watch::Receiver<bool>) -> Result<(), ()> {
        if item == 1000 {
            panic!("worker interrupted");
        }
        self.peak
            .fetch_max(self.running.fetch_add(1, SeqCst) + 1, SeqCst);
        self.entered.add_permits(1);
        tokio::select! {
            _=stop.wait_for(|s|*s)=>{},
            permit=self.releases.acquire()=>permit.unwrap().forget()
        }
        self.running.fetch_sub(1, SeqCst);
        self.exited.add_permits(1);
        Ok(())
    }
}
async fn wait(s: &Semaphore, n: u32) {
    timeout(Duration::from_secs(3), s.acquire_many(n))
        .await
        .unwrap()
        .unwrap()
        .forget();
}

#[tokio::test(start_paused = true)]
async fn idle_has_no_timer_or_writer_polling() {
    let q = QueueTest::empty();
    let (stop, recv) = watch::channel(false);
    let work = tokio::spawn(drive(q.clone(), recv));
    tokio::task::yield_now().await;
    tokio::time::advance(Duration::from_secs(86400)).await;
    tokio::task::yield_now().await;
    assert_eq!(q.scans.load(SeqCst), 1);
    stop.send_replace(true);
    work.await.unwrap().unwrap();
}
#[tokio::test]
async fn coalesced_wakes_drain_only_within_capacity() {
    let q = QueueTest::empty();
    let (stop, recv) = watch::channel(false);
    let work = tokio::spawn(drive(q.clone(), recv));
    q.enqueue(0..3);
    wait(&q.entered, 3).await;
    for i in 3..30 {
        q.enqueue([i]);
    }
    assert_eq!(q.entries.lock().unwrap().len(), 27);
    q.releases.add_permits(30);
    wait(&q.exited, 30).await;
    stop.send_replace(true);
    work.await.unwrap().unwrap();
    assert_eq!(q.peak.load(SeqCst), 3);
    assert_eq!(q.running.load(SeqCst), 0);
}
#[tokio::test]
async fn shutdown_joins_claimed_work_before_releasing_the_profile() {
    let q = QueueTest::empty();
    q.enqueue(0..10);
    let (stop, recv) = watch::channel(false);
    let work = tokio::spawn(drive(q.clone(), recv));
    wait(&q.entered, 3).await;
    stop.send_replace(true);
    work.await.unwrap().unwrap();
    assert_eq!(q.exited.available_permits(), 3);
    assert_eq!(q.entries.lock().unwrap().len(), 7);
}
#[tokio::test]
async fn lost_worker_stops_siblings_and_returns_a_fault() {
    let q = QueueTest::empty();
    q.enqueue([1, 2, 1000]);
    let (_stop, recv) = watch::channel(false);
    assert_eq!(
        timeout(Duration::from_secs(3), drive(q.clone(), recv))
            .await
            .unwrap(),
        Err(Fault::WorkerLost)
    );
    assert_eq!(q.running.load(SeqCst), 0);
}
