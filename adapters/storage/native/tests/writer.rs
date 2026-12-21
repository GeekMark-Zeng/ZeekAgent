use std::{sync::Arc, time::Duration};

use rusqlite::{Connection, OpenFlags};
use tempfile::TempDir;
use tokio::sync::oneshot;
use zeekagent_storage::{DatabaseError, Writer};

struct Store {
    db: Writer,
    reader: Connection,
    _dir: TempDir,
}

async fn store() -> Store {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("service.db");
    let db = Writer::open(path.clone(), 4, Duration::ZERO).await.unwrap();
    db.write(|tx| {
        tx.execute_batch("CREATE TABLE records (id INTEGER PRIMARY KEY, n INTEGER NOT NULL)")
    })
    .await
    .unwrap();
    let reader = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
    Store {
        db,
        reader,
        _dir: dir,
    }
}

fn count(db: &Connection) -> i64 {
    db.query_row("SELECT count(*) FROM records", [], |r| r.get(0))
        .unwrap()
}

#[tokio::test]
async fn retained_notification_cannot_block_the_next_commit() {
    let s = store().await;
    let events = s.db.subscribe();
    let previous = events.snapshot();
    let outcome = tokio::time::timeout(Duration::from_secs(2), s.db.write(|_| Ok(()))).await;
    assert_eq!(previous, 1);
    outcome
        .expect("the observer stalled a committed write")
        .unwrap();
    s.db.shutdown().await.unwrap();
}

#[tokio::test]
async fn failed_operation_rolls_back_all_writes_without_publication() {
    let s = store().await;
    let events = s.db.subscribe();
    let invalid =
        s.db.write(|tx| {
            tx.execute("INSERT INTO records VALUES (1, 1)", [])?;
            tx.execute("INSERT INTO records VALUES (1, 2)", [])
        })
        .await;
    assert!(matches!(invalid, Err(DatabaseError::Sql(_))));
    assert_eq!(count(&s.reader), 0);
    assert!(!events.has_changed().unwrap());
    s.db.shutdown().await.unwrap();
}

#[tokio::test]
async fn aborted_waiter_does_not_cancel_an_admitted_write() {
    let Store { db, reader, _dir } = store().await;
    let db = Arc::new(db);
    let mut events = db.subscribe();
    let (started, on_start) = oneshot::channel();
    let (release, barrier) = oneshot::channel();
    let client = Arc::clone(&db);
    let waiter = tokio::spawn(async move {
        client
            .write(move |tx| {
                tx.execute("INSERT INTO records VALUES (4, 9)", [])?;
                started.send(()).unwrap();
                barrier.blocking_recv().unwrap();
                Ok(())
            })
            .await
    });
    on_start.await.unwrap();
    assert_eq!(count(&reader), 0);
    assert!(!events.has_changed().unwrap());
    waiter.abort();
    assert!(waiter.await.unwrap_err().is_cancelled());
    release.send(()).unwrap();
    events.changed().await.unwrap();
    assert_eq!(count(&reader), 1);
    Arc::into_inner(db).unwrap().shutdown().await.unwrap();
}

#[tokio::test]
async fn snapshot_read_does_not_hold_up_an_independent_writer() {
    let mut s = store().await;
    let view = s.reader.transaction().unwrap();
    assert_eq!(count(&view), 0);
    let committed =
        s.db.write(|tx| tx.execute("INSERT INTO records VALUES (1,42)", []))
            .await
            .unwrap();
    assert_eq!(committed.value, 1);
    assert_eq!(count(&view), 0);
    view.commit().unwrap();
    assert_eq!(count(&s.reader), 1);
    s.db.shutdown().await.unwrap();
}

#[tokio::test]
async fn foreign_key_error_at_commit_produces_no_notification() {
    let s = store().await;
    let mut events = s.db.subscribe();
    let result = s.db.write(|tx| {
        tx.execute_batch("CREATE TABLE children (owner REFERENCES records(id) DEFERRABLE INITIALLY DEFERRED);
                          INSERT INTO children VALUES (1);")
    }).await;
    assert!(matches!(result, Err(DatabaseError::Unconfirmed(_))));
    assert!(!events.has_changed().unwrap());
    s.db.write(|tx| tx.execute("INSERT INTO records VALUES (1,2)", []))
        .await
        .unwrap();
    events.changed().await.unwrap();
    assert_eq!(events.snapshot(), 2);
    s.db.shutdown().await.unwrap();
}

#[tokio::test]
async fn busy_before_begin_never_invokes_the_operation() {
    let Store {
        db,
        reader: _,
        _dir,
    } = store().await;
    let external = Connection::open(_dir.path().join("service.db")).unwrap();
    external.execute_batch("BEGIN IMMEDIATE").unwrap();
    let err = db
        .write::<(), _>(|_| panic!("operation ran without ownership"))
        .await
        .unwrap_err();
    assert!(
        matches!(err, DatabaseError::Sql(e) if e.sqlite_error_code() == Some(rusqlite::ErrorCode::DatabaseBusy))
    );
    external.execute_batch("ROLLBACK").unwrap();
    db.shutdown().await.unwrap();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn concurrent_updates_take_their_precondition_inside_the_transaction() {
    let s = store().await;
    s.db.write(|tx| tx.execute("INSERT INTO records VALUES (1, 0)", []))
        .await
        .unwrap();
    let writer = Arc::new(s.db);
    let mut contenders = tokio::task::JoinSet::new();
    for _ in 0..24 {
        let db = Arc::clone(&writer);
        contenders.spawn(async move {
            db.write(|tx| tx.execute("UPDATE records SET n=1 WHERE id=1 AND n=0", []))
                .await
                .unwrap()
                .value
        });
    }
    let mut won = 0;
    while let Some(result) = contenders.join_next().await {
        won += result.unwrap();
    }
    assert_eq!(won, 1);
    Arc::into_inner(writer).unwrap().shutdown().await.unwrap();
}

#[tokio::test]
async fn worker_failure_reports_an_uncertain_outcome_and_stops_admission() {
    let s = store().await;
    let result =
        s.db.write::<(), _>(|tx| {
            tx.execute("INSERT INTO records VALUES (1, 3)", [])?;
            panic!("simulated interruption");
        })
        .await;
    assert!(matches!(result, Err(DatabaseError::UnknownOutcome)));
    let later = s.db.write(|_| Ok(())).await;
    assert!(matches!(
        later,
        Err(DatabaseError::Closed | DatabaseError::UnknownOutcome)
    ));
    assert!(matches!(
        s.db.shutdown().await,
        Err(DatabaseError::UnknownOutcome)
    ));
    assert_eq!(count(&s.reader), 0);
}

#[tokio::test]
async fn control_precedes_dispatch_without_starving_accepted_work() {
    use zeekagent_storage::Priority::{Control, Normal, Ready};
    let dir = tempfile::tempdir().unwrap();
    let writer = Arc::new(
        Writer::open(dir.path().join("queue.db"), 16, Duration::ZERO)
            .await
            .unwrap(),
    );
    let (entered, waiting) = oneshot::channel();
    let (release, gate) = oneshot::channel();
    let first = writer.clone();
    let started = tokio::spawn(async move {
        first
            .write(move |db| {
                entered.send(()).unwrap();
                gate.blocking_recv().unwrap();
                db.execute_batch("CREATE TABLE test(n INTEGER)")
            })
            .await
            .unwrap()
    });
    waiting.await.unwrap();
    let mut jobs = vec![];
    for (index, priority) in [Normal, Ready, Ready, Ready, Ready, Control, Control, Normal]
        .into_iter()
        .enumerate()
    {
        let operation = writer.scheduled::<_, DatabaseError, _>(priority, move |db| {
            db.execute("INSERT INTO test(n) VALUES(?)", [index])?;
            Ok(())
        });
        let mut operation = Box::pin(operation);
        std::future::poll_fn(|cx| {
            assert!(operation.as_mut().poll(cx).is_pending());
            std::task::Poll::Ready(())
        })
        .await;
        jobs.push(operation);
    }
    release.send(()).unwrap();
    started.await.unwrap();
    for job in jobs {
        job.await.unwrap();
    }
    let order = writer
        .write(|db| {
            db.prepare("SELECT n FROM test ORDER BY rowid")?
                .query_map([], |r| r.get::<_, i64>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()
        })
        .await
        .unwrap()
        .value;
    assert_eq!(order, [5, 6, 1, 2, 3, 0, 4, 7]);
    Arc::into_inner(writer).unwrap().shutdown().await.unwrap()
}
