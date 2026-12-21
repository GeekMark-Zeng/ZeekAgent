//! Local process counters only. No request data or paths are sampled.
use serde_json::{Value, json};

#[cfg(windows)]
fn heap() -> Option<Value> {
    use windows_sys::Win32::System::Memory::{
        GetProcessHeap, GetProcessHeaps, HEAP_SUMMARY, HeapSummary,
    };
    // Private heaps may be destroyed concurrently. The default process heap
    // stays valid for the lifetime of this process and needs no external lock.
    let mut counters = HEAP_SUMMARY {
        cb: std::mem::size_of::<HEAP_SUMMARY>() as u32,
        ..Default::default()
    };
    // SAFETY: the process heap is owned by this process. The buffer has the
    // documented layout and size. A zero capacity queries only the heap count.
    let count = unsafe {
        let handle = GetProcessHeap();
        if handle.is_null() || HeapSummary(handle, 0, &mut counters) == 0 {
            return None;
        }
        GetProcessHeaps(0, std::ptr::null_mut())
    };
    Some(
        json!({"process_heap_count":count,"default_allocated":counters.cbAllocated,
        "default_committed":counters.cbCommitted,"default_reserved":counters.cbReserved}),
    )
}

pub fn resident_allocations() -> Value {
    // SAFETY: this process links the same thread-safe SQLite instance as the
    // store. The read-only counter takes no pointers and performs no mutation.
    let bytes = unsafe { rusqlite::ffi::sqlite3_memory_used() };
    #[cfg(windows)]
    let system = heap();
    #[cfg(not(windows))]
    let system = None::<Value>;
    json!({"heap":system,"sqlite_bytes":bytes})
}

#[test]
fn counters_reflect_the_linked_engine() {
    let _db = rusqlite::Connection::open_in_memory().unwrap();
    let stats = resident_allocations();
    assert!(stats["sqlite_bytes"].as_u64().unwrap() > 0);
    #[cfg(windows)]
    {
        let h = &stats["heap"];
        assert!(h["process_heap_count"].as_u64().unwrap() > 0);
        assert!(h["default_allocated"].as_u64().unwrap() > 0);
        assert!(h["default_committed"].as_u64().unwrap() > 0);
    }
}
