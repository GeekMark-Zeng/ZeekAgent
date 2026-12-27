//! Test side of the Windows preview lifecycle suite. The browser still
//! authenticates to the production router and receives a frozen input set.
use super::*;
use std::io::{Read, stdin};

struct Recorder {
    journal: Journal,
    interrupt: Option<watch::Sender<bool>>,
}

impl BrowserJournal for Recorder {
    fn authority(&self) -> JournalResult<'_, Authority> {
        self.journal.authority()
    }

    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String> {
        self.journal.publish(artifact)
    }

    fn persist(&self, entry: Entry) -> JournalResult<'_, ()> {
        Box::pin(async move {
            let pending = matches!(&entry, Entry::Checkpoint { checkpoint, .. }
                if checkpoint["kind"] == "intent" && checkpoint["index"] == 1);
            self.journal.persist(entry).await?;
            if pending && let Some(stop) = self.interrupt.clone() {
                tokio::spawn(async move {
                    sleep(Duration::from_millis(100)).await;
                    let _ = stop.send(true);
                });
            }
            Ok(())
        })
    }
}

async fn scenarios(host: BrowserHost, root: &Path) -> Vec<Value> {
    let cases: Vec<Value> =
        serde_json::from_slice(&fs::read(root.join("scenarios.json")).unwrap()).unwrap();
    assert!((1..=16).contains(&cases.len()));
    timeout(Duration::from_secs(12), async {
        while host.available().is_err() {
            sleep(Duration::from_millis(25)).await;
        }
    })
    .await
    .unwrap();
    let mut reports = Vec::new();
    let source = root.join("snapshot");
    assert_eq!(
        source.canonicalize().unwrap().parent(),
        Some(root.canonicalize().unwrap().as_path())
    );
    let files = Files::open("ws", &source, &[], Default::default()).unwrap();
    for raw in cases {
        let mut live = authority();
        live.binding.session_id = "test-session".into();
        live.binding.run_id = "test-run".into();
        live.binding.run_generation = 3;
        let scenario = Scenario::parse(raw).unwrap();
        let inputs = scenario
            .input_paths()
            .iter()
            .map(|p| PathTarget::file(p).unwrap())
            .collect();
        let manifest = files
            .prepare_browser_snapshot(CaptureSettings {
                inputs: Some(inputs),
                ..Default::default()
            })
            .unwrap();
        let Decision::Allow(grant) = live.decide(manifest.action()) else {
            panic!("capture denied")
        };
        let inputs = manifest
            .capture(grant, &StopToken::default(), || Ok(live.clone()))
            .unwrap();
        let cancel = scenario.entry_path() == "cancel.html";
        let execution = host.prepare(inputs, scenario, 4 * 1024 * 1024).unwrap();
        let Decision::Allow(grant) = live.decide(execution.action()) else {
            panic!("browser denied")
        };
        let (stop, changed) = watch::channel(false);
        let recorder = Recorder {
            journal: Journal {
                authority: live,
                folder: root.to_owned(),
            },
            interrupt: cancel.then(|| stop.clone()),
        };
        let result = execution.run(grant, Arc::new(recorder), changed).await;
        let report = match result {
            Err(error @ zeekagent_browser::Error::Unknown) if cancel => {
                json!({"_cancelled":true,"reason":error.to_string()})
            }
            Ok(outcome) if !cancel => outcome.report,
            other => panic!("Unexpected cancellation outcome: {other:?}"),
        };
        reports.push(report);
    }
    reports
}

#[tokio::test]
#[ignore = "requires the Windows Studio test host"]
async fn paired_host() {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(3)
        .unwrap();
    let base = repo
        .join(".dev/studio-client/tmp/browser-host-live")
        .canonicalize()
        .unwrap();
    let root = PathBuf::from(std::env::var_os("ZEEK_DESKTOP_SCENARIOS").unwrap());
    assert_eq!(root.canonicalize().unwrap().parent(), Some(base.as_path()));
    assert!(
        root.file_name()
            .unwrap()
            .to_string_lossy()
            .starts_with("run-")
    );
    let mut raw = [0; 64];
    stdin().read_exact(&mut raw).unwrap();
    let mut key = [0; 32];
    for (pair, slot) in raw.as_chunks::<2>().0.iter().zip(key.iter_mut()) {
        *slot = u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap();
    }
    let host = BrowserHost::new(Some(key));
    let db = tempfile::tempdir().unwrap();
    let server = Server::bind_paired(
        "127.0.0.1:0".parse().unwrap(),
        db.path().join("service"),
        vec![],
        host.clone(),
    )
    .await
    .unwrap();
    let port = server.address().port();
    let (end, stop) = oneshot::channel();
    let task = tokio::spawn(server.serve(async move {
        let _ = stop.await;
    }));
    publish(&root, "endpoint.json", json!(port));
    let result = tokio::spawn({
        let directory = root.clone();
        async move { scenarios(host, &directory).await }
    })
    .await;
    match result {
        Ok(reports) => publish(&root, "result.json", json!(reports)),
        Err(error) => {
            fs::write(root.join("error.txt"), error.to_string()).unwrap();
            panic!("scenario failure: {error}");
        }
    }
    timeout(Duration::from_secs(15), async {
        while !root.join("retire").exists() {
            sleep(Duration::from_millis(25)).await;
        }
    })
    .await
    .unwrap();
    end.send(()).unwrap();
    task.await.unwrap().unwrap();
}

fn publish(root: &Path, name: &str, data: Value) {
    let tmp = root.join("publish.tmp");
    fs::File::create_new(&tmp)
        .unwrap()
        .write_all(data.to_string().as_bytes())
        .unwrap();
    fs::rename(tmp, root.join(name)).unwrap();
}
