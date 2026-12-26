use super::*;

fn run_guard(frames: &[&str], mode: guard::Mode) -> std::io::Result<Vec<Value>> {
    let root = Scratch::new();
    let (tx, rx) = std::sync::mpsc::channel();
    for item in frames {
        tx.send((*item).to_string()).unwrap();
    }
    drop(tx);
    let mut records = vec![];
    guard::serve(&rx, &mut records, &root.0, Duration::from_secs(1), mode, 0)?;
    records
        .split(|&b| b == b'\n')
        .filter(|s| !s.is_empty())
        .map(|s| serde_json::from_slice(s).map_err(std::io::Error::other))
        .collect()
}

#[test]
fn a_guard_can_return_only_a_completed_writable_snapshot() {
    let records = run_guard(
        &[
            "D 64617461",
            "F false 3 646174612f6d61726b6572",
            "B 000aff",
            "READY",
            "EXPORT",
            "NEXT",
            "NEXT",
            "NEXT",
        ],
        guard::Mode::Command,
    )
    .unwrap();
    assert_eq!(
        records,
        vec![
            json!({"guard":1}),
            json!({"ready":true}),
            json!({"directory":"64617461"}),
            json!({"file":"646174612f6d61726b6572","size":3}),
            json!({"bytes":"000aff"}),
            json!({"complete":true})
        ]
    );
}

#[test]
fn readonly_input_has_no_export_capability() {
    for mode in [guard::Mode::ReadOnly, guard::Mode::Scratch] {
        assert!(run_guard(&["READY", "EXPORT"], mode).is_err());
    }
}

#[test]
fn a_command_has_an_independent_label_namespace() {
    let mut launch = plan();
    launch.identity.environment = zeekagent_domain::new_id("zeek-cmd-env");
    launch.read_only = false;
    launch.validate().unwrap();
    let create = launch.definition();
    assert!(create["HostConfig"]["Binds"].is_null());
    assert_eq!(create["HostConfig"]["NetworkMode"], "none");
    assert!(
        create["Labels"]["zeek.environment"]
            .as_str()
            .unwrap()
            .starts_with("zeek-cmd-env_")
    );
}

#[derive(Clone, Copy)]
pub(super) enum Scenario {
    Completed,
    Truncated,
    InvalidFrame,
    Oversized,
    Alias,
    WrongOwner,
    Slow,
    ShortFile,
}

impl Scenario {
    pub(super) async fn output(self, io: &mut BufReader<DuplexStream>) -> std::io::Result<()> {
        let sink = io.get_mut();
        if matches!(self, Self::Slow) {
            sink.read_to_end(&mut Vec::new()).await?;
            return Ok(());
        }
        for (channel, data) in [(1u8, &b"{\"complete\":true}\n"[..]), (2, &[255, 0, 27][..])] {
            sink.write_all(&[channel, 0]).await?;
            sink.write_all(&[0, 0]).await?;
            let extra = u32::from(
                matches!(self, Self::InvalidFrame)
                    || channel == 2 && matches!(self, Self::Truncated),
            );
            sink.write_u32(data.len() as u32 + extra).await?;
            sink.write_all(data).await?;
        }
        Ok(())
    }

    pub(super) fn exit(self) -> Value {
        let owner = if matches!(self, Self::WrongOwner) {
            EXEC
        } else {
            CONTAINER
        };
        json!({"ExitCode":3,"Running":false,"ID":EXEC,"ContainerID":owner})
    }

    pub(super) async fn export(self, socket: &mut BufReader<DuplexStream>) -> std::io::Result<()> {
        let mut replies = vec![
            json!({"directory":hex::encode("notes")}),
            json!({"file":hex::encode("notes/data"),"size":if matches!(self,Self::Oversized){600}else{3}}),
            json!({"bytes":if matches!(self, Self::ShortFile){"01"}else{"0aff00"}}),
        ];
        if matches!(self, Self::Alias) {
            replies.push(json!({"file":hex::encode("Notes/Data"),"size":0}));
        }
        for event in replies {
            frame(socket, &event).await?;
            let mut next = String::new();
            if socket.read_line(&mut next).await? == 0 {
                return Ok(());
            }
            assert_eq!(next, "NEXT\n");
        }
        frame(socket, &json!({"complete":true})).await
    }
}

fn sample() -> (Plan, Inputs, CommandLimits) {
    let mut request = plan();
    request.identity.environment = zeekagent_domain::new_id("zeek-cmd-env");
    request.read_only = false;
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let limits = CommandLimits {
        timeout: Duration::from_secs(2),
        max_output: 1024,
        max_bytes: 512,
        max_file_bytes: 512,
        max_files: 32,
    };
    (request, inputs, limits)
}

async fn run(case: Scenario, adjust: impl FnOnce(&mut CommandLimits)) -> Result<CommandExit> {
    let (plan, inputs, mut limits) = sample();
    adjust(&mut limits);
    let fake = Fake::default();
    fake.0.lock().unwrap().command = Some(case);
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let access = Arc::new(Policy(AtomicBool::new(true)));
    let exit = engine
        .command(plan, inputs, limits, access, std::future::pending())
        .await;
    let state = fake.0.lock().unwrap();
    assert!(state.requests.last().unwrap().contains("?force=true"));
    assert_eq!(
        state
            .requests
            .iter()
            .filter(|s| s.contains("?force=true"))
            .count(),
        1
    );
    exit
}

#[tokio::test]
async fn command_output_is_opaque_and_independent_of_the_guard_and_nonzero_exit() {
    let value = run(Scenario::Completed, |_| {}).await.unwrap();
    assert_eq!(value.code, 3);
    assert_eq!(value.reason, ExitReason::Completed);
    assert_eq!(value.stdout, b"{\"complete\":true}\n");
    assert_eq!(value.stderr, [255, 0, 27]);
    let snapshot = value.workspace.unwrap();
    assert_eq!(snapshot.directories, ["notes"]);
    assert_eq!(
        snapshot.files,
        vec![("notes/data".to_owned(), vec![10, 255, 0])]
    );
}

#[tokio::test]
async fn an_incomplete_output_stream_is_never_a_complete_command() {
    assert!(matches!(
        run(Scenario::Truncated, |_| {}).await,
        Err(Error::Transport)
    ));
}

#[tokio::test]
async fn a_bad_frame_boundary_fails_as_a_protocol_error() {
    assert!(matches!(
        run(Scenario::InvalidFrame, |_| {}).await,
        Err(Error::Protocol)
    ));
}

#[tokio::test]
async fn the_guard_cannot_publish_a_truncated_file() {
    assert!(matches!(
        run(Scenario::ShortFile, |_| {}).await,
        Err(Error::Protocol)
    ));
}

#[tokio::test]
async fn multiple_spellings_of_a_path_abort_the_entire_export() {
    assert!(matches!(
        run(Scenario::Alias, |_| {}).await,
        Err(Error::Authority)
    ));
}

#[tokio::test]
async fn the_exit_must_belong_to_the_same_container() {
    assert!(matches!(
        run(Scenario::WrongOwner, |_| {}).await,
        Err(Error::Authority)
    ));
}

#[tokio::test]
async fn an_oversized_export_never_produces_a_writable_snapshot() {
    let value = run(Scenario::Oversized, |_| {}).await.unwrap();
    assert_eq!(value.reason, ExitReason::OutputLimit);
    assert!(value.workspace.is_none());
}

#[tokio::test]
async fn stdout_and_stderr_share_a_limit() {
    let value = run(Scenario::Completed, |limits| limits.max_output = 18)
        .await
        .unwrap();
    assert_eq!(value.reason, ExitReason::OutputLimit);
    assert!(value.workspace.is_none());
}

#[tokio::test]
async fn a_timeout_stops_the_exact_container_without_an_export() {
    let value = run(Scenario::Slow, |limits| {
        limits.timeout = Duration::from_millis(250)
    })
    .await
    .unwrap();
    assert_eq!(value.reason, ExitReason::Timeout);
    assert!(value.workspace.is_none());
}

#[tokio::test]
async fn an_mcp_only_image_is_refused_before_command_creation() {
    let (plan, inputs, limits) = sample();
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let value = engine
        .command(
            plan,
            inputs,
            limits,
            Arc::new(Policy(AtomicBool::new(true))),
            std::future::pending(),
        )
        .await;
    assert!(matches!(value, Err(Error::Unsupported)));
    assert!(fake.0.lock().unwrap().definition.is_none());
}

#[tokio::test]
async fn denied_before_creation_sends_no_launch_or_cleanup_to_the_engine() {
    let fake = Fake::default();
    let engine = Engine::with_connector(Arc::new(fake.clone()));
    let access = Arc::new(Policy(AtomicBool::new(false)));
    let inputs = Inputs {
        schema_version: 1,
        ..Default::default()
    };
    let launch = engine
        .start(plan(), inputs, Zeroizing::new(vec![]), access)
        .await;
    assert!(matches!(launch, Err(Error::Authority)));
    tokio::task::yield_now().await;
    tokio::time::sleep(Duration::from_millis(25)).await;
    assert!(fake.0.lock().unwrap().requests.is_empty());
}
