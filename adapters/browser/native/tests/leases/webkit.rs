use super::*;
use zeekagent_sandbox::Sandbox;

#[derive(Default)]
struct Capture {
    journal: Journal,
    images: Mutex<Vec<Artifact>>,
}

impl BrowserJournal for Capture {
    fn authority(&self) -> JournalResult<'_, Authority> {
        self.journal.authority()
    }

    fn persist(&self, entry: Entry) -> JournalResult<'_, ()> {
        self.journal.persist(entry)
    }

    fn publish(&self, artifact: Artifact) -> JournalResult<'_, String> {
        Box::pin(async move {
            let mut files = self.images.lock().unwrap();
            files.push(artifact);
            Ok(format!("artifact-{}", files.len()))
        })
    }
}

fn runtime() -> std::path::PathBuf {
    std::env::var_os("ZEEK_TEST_CORE_RUNTIME")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| {
            std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
                .ancestors()
                .nth(3)
                .unwrap()
                .join("desktop-resources/core-runtime")
        })
}

fn sandbox() -> Sandbox {
    Sandbox::probe(&runtime().join("wxc-exec.exe"), []).unwrap()
}

fn prepare(
    host: &Host,
    sandbox: &Sandbox,
    page: &tempfile::TempDir,
) -> zeekagent_browser::Prepared {
    let source = page.path().join("entry.html");
    fs::write(
        &source,
        r#"<!doctype html><meta charset="utf-8"><h1>Frozen snapshot</h1>
        <button onclick="this.textContent='Saved'">save</button>"#,
    )
    .unwrap();
    fs::write(page.path().join("details.dat"), vec![3u8; 541_902]).unwrap();
    // Studio excludes the installed runtime from every project, including
    // the current executable's own directory.
    let tree = Files::open("workspace", page.path(), &[runtime()], Default::default()).unwrap();
    let snapshot = tree.prepare_browser_snapshot(Default::default()).unwrap();
    let live = base_authority();
    let Decision::Allow(grant) = live.decide(snapshot.action()) else {
        panic!("snapshot authorization")
    };
    let frozen = snapshot
        .capture(grant, &StopToken::default(), || Ok(live.clone()))
        .unwrap();
    fs::write(source, "replaced").unwrap();
    let scenario = Scenario::parse(json!({
        "engine":"webkit","entry_path":"entry.html","input_paths":["entry.html","details.dat"],
        "calls":[
            {"tool":"browser_verify_text_visible","arguments":{"text":"Frozen snapshot"}},
            {"tool":"browser_verify_expression","arguments":{"function":"async () => (await (await fetch('details.dat')).arrayBuffer()).byteLength === 541902"}},
            {"tool":"browser_verify_expression","arguments":{"function":"async () => !(await fetch('absent.txt')).ok"}},
            {"tool":"browser_click","arguments":{"target":"button"}},
            {"tool":"browser_verify_text_visible","arguments":{"text":"Saved"},"requirement":"click"},
            {"tool":"browser_take_screenshot","arguments":{"type":"png","filename":"check.png"}}
        ],"timeout_seconds":40,
    })).unwrap();
    assert!(
        host.prepare(frozen.clone(), scenario.clone(), 4 * 1024 * 1024)
            .is_err()
    );
    host.prepare_webkit(frozen, scenario, 4 * 1024 * 1024, sandbox)
        .unwrap()
}

#[tokio::test]
#[ignore = "requires the pinned Windows WebKit runtime and process containers"]
async fn webkit_uses_an_owned_snapshot_without_exposing_a_chromium_lease() {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    let epoch = control.register(capability()).unwrap();
    let mut events = control.events(&epoch).unwrap();
    let page = tempfile::tempdir().unwrap();
    let plan = prepare(&host, &sandbox(), &page);
    let Decision::Allow(grant) = base_authority().decide(plan.action()) else {
        panic!("browser grant")
    };
    let capture = Arc::new(Capture::default());
    let (_stop, lifetime) = watch::channel(false);
    let result = plan.run(grant, capture.clone(), lifetime).await.unwrap();
    assert!(result.passed, "{}", result.report);
    assert_eq!(result.report["engine"], "webkit");
    assert_eq!(result.report["runtime"], "playwright");
    assert_eq!(result.report["security"]["network_denied"], true);
    assert_eq!(result.report["security"]["process_container"], true);
    assert_eq!(result.report["completed_calls"], 7);
    assert!(
        capture
            .images
            .lock()
            .unwrap()
            .iter()
            .any(|asset| asset.media_type == "image/png" && asset.data.starts_with(b"\x89PNG"))
    );
    assert!(
        tokio::time::timeout(Duration::from_millis(30), events.recv())
            .await
            .is_err()
    );
}

#[tokio::test]
#[ignore = "requires the pinned Windows WebKit runtime and process containers"]
async fn revocation_during_a_durable_webkit_intent_prevents_opening_the_page() {
    let host = Host::new(Some([10; 32]));
    let control = host.authenticate(&"0a".repeat(32)).unwrap();
    let epoch = control.register(capability()).unwrap();
    let _events = control.events(&epoch).unwrap();
    let page = tempfile::tempdir().unwrap();
    let runtime = sandbox();
    let cold = std::time::Instant::now();
    let first = prepare(&host, &runtime, &page);
    let elapsed = cold.elapsed();
    let warm = std::time::Instant::now();
    let page = tempfile::tempdir().unwrap();
    let plan = prepare(&host, &runtime, &page);
    eprintln!(
        "WebKit preparation with a fresh snapshot: cold {elapsed:?}, warm {:?}",
        warm.elapsed()
    );
    assert_ne!(first.action().fingerprint, plan.action().fingerprint);
    let Decision::Allow(grant) = base_authority().decide(plan.action()) else {
        panic!("browser grant")
    };
    let records = Arc::new(Capture::default());
    *records.journal.pause_intent.lock().unwrap() = true;
    let (_stop, lifetime) = watch::channel(false);
    let task = tokio::spawn(plan.run(grant, records.clone(), lifetime));
    tokio::time::timeout(Duration::from_secs(20), records.journal.waiting.notified())
        .await
        .unwrap();
    let id = {
        let entries = records.journal.records.lock().unwrap();
        let Entry::Started { execution_id, .. } = &entries[0] else {
            panic!("missing launch")
        };
        execution_id.clone()
    };
    assert!(matches!(
        control.claim(&epoch, &id, CLAIM).await,
        Err(Error::Denied)
    ));
    assert!(matches!(
        control.resource(&epoch, &id, "entry.html").await,
        Err(Error::Denied)
    ));
    assert!(matches!(
        control.report(&epoch, &id, ready()).await,
        Err(Error::Denied)
    ));
    *records.journal.change.lock().unwrap() = true;
    records.journal.resume.notify_one();
    assert!(matches!(task.await.unwrap(), Err(Error::Unknown)));
    assert!(records.images.lock().unwrap().is_empty());
    assert!(matches!(
        records.journal.records.lock().unwrap().last(),
        Some(Entry::Unknown { .. })
    ));
}
