//! Native process-tree emitter. The monitor observes real process creation,
//! not test source or a mocked receipt. The leaf argument is a file marker.
use std::{env, io::Write, process::Command, thread, time::Duration};

fn main() {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let worker = env::current_exe().unwrap();
    let marker = env::current_dir().unwrap().join("book.py");
    let leaf = || {
        assert!(
            Command::new(&worker)
                .arg("-B")
                .arg(&marker)
                .status()
                .unwrap()
                .success()
        );
    };
    if args.first().is_some_and(|s| s == "--relay") {
        leaf();
        return;
    }
    if args.len() == 2 && args[0] == "-B" {
        assert_eq!(std::path::Path::new(&args[1]), marker);
        assert_eq!(std::fs::read(marker).unwrap(), b"marker");
        thread::sleep(Duration::from_millis(100));
        return;
    }
    assert_eq!(&args[..4], ["-B", "-m", "unittest", "-v"]);
    eprint!("test_save (test_store.Store.test_save) ... ");
    std::io::stderr().flush().unwrap();
    match args[4].as_str() {
        "direct" => {
            leaf();
            leaf();
        }
        "output" => println!("{worker:?} {marker:?}"),
        "indirect" => assert!(
            Command::new(&worker)
                .arg("--relay")
                .status()
                .unwrap()
                .success()
        ),
        _ => panic!("unknown fixture case"),
    }
    eprintln!("ok");
}
