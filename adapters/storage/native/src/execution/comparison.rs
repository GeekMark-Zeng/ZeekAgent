//! Immutable text projections shared by workspace and recorded comparisons.
//! Keep a sparse index every 64 display rows. Long lines remain addressable
//! without either truncating them or allocating one String per source line.
use std::{
    collections::{HashMap, VecDeque},
    ops::Range,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use serde_json::{Value, json};
use similar::{DiffOp, DiffTag, TextDiff};

use crate::{Call, Error, Result, store::ReadView};

pub(super) const MAX_BYTES: u64 = 4 * 1024 * 1024;
const PREVIEW_BYTES: usize = 256 * 1024;
const PREVIEW_LINES: usize = 20_000;
const MAX_MATCHES: usize = 2_000_000;
const PAGE: usize = 64;
const SEGMENT: usize = 2048;
const CACHE_BYTES: usize = 192 * 1024 * 1024;

pub(super) fn decode(bytes: Vec<u8>) -> Option<String> {
    let result = if bytes.starts_with(&[255, 254, 0, 0]) || bytes.starts_with(&[0, 0, 254, 255]) {
        if !bytes.len().is_multiple_of(4) {
            return None;
        }
        let parse = if bytes[0] == 255 {
            u32::from_le_bytes
        } else {
            u32::from_be_bytes
        };
        bytes[4..]
            .as_chunks::<4>()
            .0
            .iter()
            .map(|chunk| char::from_u32(parse(*chunk)))
            .collect::<Option<String>>()?
    } else if bytes.starts_with(&[255, 254]) || bytes.starts_with(&[254, 255]) {
        if !bytes.len().is_multiple_of(2) {
            return None;
        }
        let parse = if bytes[0] == 255 {
            u16::from_le_bytes
        } else {
            u16::from_be_bytes
        };
        char::decode_utf16(bytes[2..].as_chunks::<2>().0.iter().copied().map(parse))
            .collect::<std::result::Result<String, _>>()
            .ok()?
    } else {
        let mut text = String::from_utf8(bytes).ok()?;
        if text.starts_with('\u{feff}') {
            text.drain(..3);
        }
        text
    };
    if result
        .bytes()
        .any(|b| b < 32 && !matches!(b, b'\t' | b'\r' | b'\n' | 12))
    {
        return None;
    }
    Some(result)
}

fn lines(mut text: &str) -> impl Iterator<Item = &str> {
    std::iter::from_fn(move || {
        if text.is_empty() {
            return None;
        }
        let end = match text.find(['\r', '\n']) {
            Some(n) if text[n..].starts_with("\r\n") => n + 2,
            Some(n) => n + 1,
            None => text.len(),
        };
        let (line, next) = text.split_at(end);
        text = next;
        Some(line)
    })
}

fn segments(line: &str) -> impl Iterator<Item = &str> {
    let mut content = line.trim_end_matches(['\r', '\n']);
    let mut first = true;
    std::iter::from_fn(move || {
        if !first && content.is_empty() {
            return None;
        }
        first = false;
        let end = if content.len() <= SEGMENT {
            content.len()
        } else {
            content
                .char_indices()
                .nth(SEGMENT)
                .map_or(content.len(), |(i, _)| i)
        };
        let (part, next) = content.split_at(end);
        content = next;
        Some(part)
    })
}

struct Side {
    text: String,
    offsets: Vec<usize>,
    continuations: Vec<(usize, usize)>,
    rows: usize,
    lines: usize,
}

impl Side {
    fn index(text: String) -> Self {
        let mut offsets = vec![];
        let mut continuations = vec![];
        let mut rows = 0;
        let mut count = 0;
        for line in lines(&text) {
            for (i, segment) in segments(line).enumerate() {
                if rows % PAGE == 0 {
                    offsets.push(segment.as_ptr() as usize - text.as_ptr() as usize);
                }
                if i != 0 {
                    continuations.push((rows, count));
                }
                rows += 1;
            }
            count += 1;
        }
        Self {
            text,
            offsets,
            continuations,
            rows,
            lines: count,
        }
    }

    fn size(&self) -> usize {
        self.text.capacity()
            + self.offsets.capacity() * size_of::<usize>()
            + self.continuations.capacity() * size_of::<(usize, usize)>()
    }

    fn row(&self, line: usize) -> usize {
        line + self.continuations.partition_point(|(_, l)| *l < line)
    }

    fn show(&self, row: usize, kind: &str) -> Value {
        let start = self.offsets[row / PAGE];
        let segment = lines(&self.text[start..])
            .flat_map(segments)
            .nth(row % PAGE)
            .unwrap_or("");
        let skipped = self.continuations.partition_point(|(n, _)| *n <= row);
        json!({"number":row+1-skipped,"content":segment,"kind":kind,
          "continuation":skipped>0 && self.continuations[skipped-1].0==row,
          "no_newline":row+1==self.rows && !self.text.ends_with(['\r','\n'])})
    }
}

struct Span {
    end: usize,
    start: usize,
    kind: &'static str,
}
#[derive(Default)]
struct View {
    spans: Vec<Span>,
    changes: Option<Vec<[usize; 5]>>,
}

impl View {
    fn total(&self) -> usize {
        self.spans.last().map_or(0, |s| s.end)
    }
    fn add(&mut self, side: &Side, range: Range<usize>, kind: &'static str) {
        if range.is_empty() {
            return;
        }
        let start = side.row(range.start);
        let length = side.row(range.end) - start;
        let lines = range.len();
        let offset = self.total();
        if let Some(changes) = &mut self.changes
            && kind != "normal"
        {
            if kind == "added"
                && self.spans.last().is_some_and(|s| s.kind == "removed")
                && let Some(last) = changes.last_mut()
            {
                last[2] = length;
                last[4] = lines;
            } else if changes.len() >= 4096 {
                self.changes = None;
            } else if kind == "added" {
                changes.push([offset, 0, length, 0, lines]);
            } else {
                changes.push([offset, length, 0, lines, 0]);
            }
        }
        self.spans.push(Span {
            end: offset + length,
            start,
            kind,
        });
    }

    fn fold(&mut self, count: usize) {
        if count > 0 {
            self.spans.push(Span {
                end: self.total() + 1,
                start: count,
                kind: "context",
            });
        }
    }

    fn show(&self, doc: &Document, index: usize) -> Value {
        let found = self.spans.partition_point(|s| s.end <= index);
        let part = &self.spans[found];
        if part.kind == "context" {
            return json!({"number":null,"content":format!("\u{22ef} {} \u{22ef}",part.start),"kind":"context",
                "continuation":false,"no_newline":false});
        }
        let before = if found == 0 {
            0
        } else {
            self.spans[found - 1].end
        };
        let side = if part.kind == "removed" {
            &doc.left
        } else {
            &doc.right
        };
        side.show(index - before + part.start, part.kind)
    }
}

fn edges(left: &[&str], right: &[&str]) -> (usize, usize) {
    let shared = left.iter().zip(right).take_while(|(a, b)| a == b).count();
    let left = &left[shared..];
    let right = &right[shared..];
    let end = left
        .iter()
        .rev()
        .zip(right.iter().rev())
        .take_while(|(a, b)| a == b)
        .count();
    (shared, end)
}

fn bounded(left: &[&str], right: &[&str]) -> bool {
    let (start, end) = edges(left, right);
    let mut count = HashMap::<&str, usize>::new();
    for line in &right[start..right.len() - end] {
        *count.entry(*line).or_default() += 1;
    }
    let mut remaining = MAX_MATCHES;
    for line in &left[start..left.len() - end] {
        let n = count.get(line).copied().unwrap_or(0);
        if n > remaining {
            return false;
        }
        remaining -= n;
    }
    true
}

pub(super) fn compare<'a, 'b>(
    a: &'b [&'a str],
    b: &'b [&'a str],
) -> Option<TextDiff<'a, 'a, 'b, str>> {
    if !bounded(a, b) {
        return None;
    }
    let deadline = Instant::now() + Duration::from_secs(2);
    let diff = TextDiff::configure()
        .newline_terminated(true)
        .deadline(deadline)
        .diff_slices(a, b);
    // Never publish an approximate edit script as measured counts.
    (Instant::now() < deadline).then_some(diff)
}

// A shortest edit script for high-distance inputs. Myers can spend its
// entire time allowance on two large files even when they share no lines.
// Hunt-Szymanski enumerates only actual matches, in reverse order per row:
// a subsequence can never consume one source position twice. Keep the same
// candidate and wall-clock limits as the small-file path. All positions
// and back-references fit in u32 under the line and match caps.
fn edits(a: &[&str], b: &[&str]) -> Option<Vec<DiffOp>> {
    if a.len() + b.len() <= PREVIEW_LINES {
        return Some(compare(a, b)?.ops().to_vec());
    }
    let deadline = Instant::now() + Duration::from_secs(2);
    let (start, end) = edges(a, b);
    let left = &a[start..a.len() - end];
    let right = &b[start..b.len() - end];
    let flip = left.len() < right.len();
    let (rows, columns) = if flip { (right, left) } else { (left, right) };
    let mut head = HashMap::new();
    const NONE: u32 = u32::MAX;
    let previous = columns
        .iter()
        .enumerate()
        .map(|(index, &column)| head.insert(column, index as u32).unwrap_or(NONE))
        .collect::<Vec<_>>();
    let mut candidates = 0;
    let mut paths = Vec::<(u32, u32, u32)>::new();
    let mut tails = Vec::<u32>::new();
    for (i, &row) in rows.iter().enumerate() {
        if i % 4096 == 0 && Instant::now() >= deadline {
            return None;
        }
        let Some(mut j) = head.get(row).copied() else {
            continue;
        };
        while j != NONE {
            candidates += 1;
            if candidates > MAX_MATCHES || (candidates % 4096 == 0 && Instant::now() >= deadline) {
                return None;
            }
            let length = tails.partition_point(|&id| paths[id as usize].1 < j);
            if length == tails.len() || paths[tails[length] as usize].1 != j {
                let prev = if length == 0 { NONE } else { tails[length - 1] };
                let id = paths.len() as u32;
                paths.push((i as u32, j, prev));
                if length == tails.len() {
                    tails.push(id)
                } else {
                    tails[length] = id
                }
            }
            j = previous[j as usize];
        }
    }
    drop(head);
    drop(previous);
    let mut path = tails.last().copied().unwrap_or(NONE);
    for id in tails.iter_mut().rev() {
        *id = path;
        path = paths[path as usize].2;
    }
    let mut ops = Vec::new();
    if start > 0 {
        ops.push(DiffOp::Equal {
            old_index: 0,
            new_index: 0,
            len: start,
        })
    }
    let mut cursor = (start, start);
    let matched = tails.into_iter().map(|id| {
        let (row, col, _) = paths[id as usize];
        let (x, y) = if flip { (col, row) } else { (row, col) };
        (start + x as usize, start + y as usize, 1)
    });
    for (x, y, count) in matched.chain(std::iter::once((a.len() - end, b.len() - end, end))) {
        let (old_index, new_index) = cursor;
        let (old_len, new_len) = (x - old_index, y - new_index);
        match (old_len, new_len) {
            (0, 0) => {}
            (0, _) => ops.push(DiffOp::Insert {
                old_index,
                new_index,
                new_len,
            }),
            (_, 0) => ops.push(DiffOp::Delete {
                old_index,
                new_index,
                old_len,
            }),
            _ => ops.push(DiffOp::Replace {
                old_index,
                old_len,
                new_index,
                new_len,
            }),
        }
        if count > 0 {
            if let Some(DiffOp::Equal { len, .. }) = ops.last_mut() {
                *len += count;
            } else {
                ops.push(DiffOp::Equal {
                    old_index: x,
                    new_index: y,
                    len: count,
                })
            }
        }
        cursor = (x + count, y + count);
    }
    (Instant::now() < deadline).then_some(ops)
}

struct Document {
    left: Side,
    right: Side,
    diff: View,
    full: View,
    ready: bool,
    meta: Value,
}

impl Document {
    fn create(a: String, b: String, meta: Value) -> Self {
        let mut doc = Self {
            left: Side::index(a),
            right: Side::index(b),
            diff: View {
                spans: vec![],
                changes: Some(vec![]),
            },
            full: View {
                spans: vec![],
                changes: Some(vec![]),
            },
            ready: false,
            meta,
        };
        if doc.left.lines == 0 || doc.right.lines == 0 {
            for view in [&mut doc.diff, &mut doc.full] {
                view.add(&doc.left, 0..doc.left.lines, "removed");
                view.add(&doc.right, 0..doc.right.lines, "added");
            }
        } else {
            // Bound auxiliary line tables on pathological inputs while keeping
            // both indexed source views readable with unchanged line numbers.
            if doc.left.lines + doc.right.lines > 2_000_000 {
                return doc;
            }
            let a = lines(&doc.left.text).collect::<Vec<_>>();
            let b = lines(&doc.right.text).collect::<Vec<_>>();
            let Some(comparison) = edits(&a, &b) else {
                return doc;
            };
            for op in comparison {
                let old = op.old_range();
                let new = op.new_range();
                if op.tag() == DiffTag::Equal {
                    doc.full.add(&doc.right, new.clone(), "normal");
                    let first = if old.start != 0 || new.start != 0 {
                        (new.start + 3).min(new.end)
                    } else {
                        new.start
                    };
                    let last = if new.end == b.len() {
                        new.end
                    } else {
                        first.max(new.end.saturating_sub(3))
                    };
                    doc.diff.add(&doc.right, new.start..first, "normal");
                    doc.diff.fold(last - first);
                    doc.diff.add(&doc.right, last..new.end, "normal");
                } else {
                    for view in [&mut doc.diff, &mut doc.full] {
                        view.add(&doc.left, old.clone(), "removed");
                        view.add(&doc.right, new.clone(), "added");
                    }
                }
            }
        }
        doc.ready = true;
        doc
    }

    fn bytes(&self) -> usize {
        self.left.size()
            + self.right.size()
            + (self.diff.spans.capacity() + self.full.spans.capacity()) * size_of::<Span>()
    }

    fn page(&self, id: &str, view: &str, offset: usize) -> Value {
        let side = match view {
            "before" => Some(&self.left),
            "after" => Some(&self.right),
            _ => None,
        };
        let projection = if view == "diff" {
            &self.diff
        } else {
            &self.full
        };
        let total = side.map_or_else(|| projection.total(), |s| s.rows);
        let rows = (offset..total.min(offset.saturating_add(PAGE)))
            .map(|n| {
                if let Some(source) = side {
                    source.show(n, "normal")
                } else {
                    projection.show(self, n)
                }
            })
            .collect::<Vec<_>>();
        let mut page = json!({"document_id":id,"view":view,"offset":offset,"page_size":PAGE,"rows":rows,
            "total_rows":total,"comparison_status":if self.ready{"ready"}else{"unavailable"}});
        if offset == 0
            && side.is_none()
            && total > PAGE
            && let Some(spans) = &projection.changes
        {
            page["change_spans"] = json!(spans);
        }
        let mut result = self.meta.clone();
        result["page"] = page;
        result
    }
}

type Counts = (usize, usize);

fn measured(diff: &[DiffOp]) -> Counts {
    diff.iter()
        .filter(|op| op.tag() != DiffTag::Equal)
        .fold((0, 0), |(a, d), op| {
            (a + op.new_range().len(), d + op.old_range().len())
        })
}

fn counts(old: Vec<u8>, new: Vec<u8>) -> std::result::Result<Counts, &'static str> {
    let old = decode(old).ok_or("binary_or_non_utf8")?;
    let new = decode(new).ok_or("binary_or_non_utf8")?;
    if old.is_empty() || new.is_empty() || old == new {
        return Ok(if old == new {
            (0, 0)
        } else {
            (lines(&new).count(), lines(&old).count())
        });
    }
    if lines(&old).count() + lines(&new).count() > 2_000_000 {
        return Err("comparison_limit");
    }
    let a = lines(&old).collect::<Vec<_>>();
    let b = lines(&new).collect::<Vec<_>>();
    Ok(measured(&edits(&a, &b).ok_or("comparison_limit")?))
}

fn preview(mut meta: Value, old: String, new: String, identical: bool) -> Value {
    let a = lines(&old).take(PREVIEW_LINES + 1).collect::<Vec<_>>();
    let b = lines(&new).take(PREVIEW_LINES + 1).collect::<Vec<_>>();
    if a.len() + b.len() > PREVIEW_LINES {
        meta["omitted_reason"] = json!("line_limit");
        return meta;
    }
    let Some(comparison) = compare(&a, &b) else {
        meta["omitted_reason"] = json!("comparison_limit");
        return meta;
    };
    let (added, deleted) = measured(comparison.ops());
    meta["added_lines"] = json!(added);
    meta["deleted_lines"] = json!(deleted);
    if identical {
        meta["omitted_reason"] = json!("metadata_only");
    }
    let path = meta["path"].as_str().unwrap_or_default();
    let patch = comparison
        .unified_diff()
        .header(&format!("a/{path}"), &format!("b/{path}"))
        .to_string();
    if patch.len() > PREVIEW_BYTES {
        let end = patch.as_bytes()[..PREVIEW_BYTES]
            .iter()
            .rposition(|b| *b == b'\n')
            .map_or(0, |n| n + 1);
        meta["truncated"] = json!(true);
        meta["diff"] = json!(&patch[..end]);
    } else {
        meta["diff"] = Value::String(patch);
    }
    meta
}

pub(super) fn meta(path: &str) -> Value {
    json!({"path":path,"diff":"","binary":false,"truncated":false})
}

struct Entry {
    token: String,
    scope: Value,
    doc: Arc<Document>,
    seen: Instant,
}

pub(crate) struct ChangeDocuments {
    entries: Mutex<VecDeque<Entry>>,
    stats: Mutex<VecDeque<(String, Counts)>>,
    permits: Arc<tokio::sync::Semaphore>,
}

impl Default for ChangeDocuments {
    fn default() -> Self {
        Self {
            entries: Mutex::default(),
            stats: Mutex::default(),
            permits: Arc::new(tokio::sync::Semaphore::new(2)),
        }
    }
}

fn expired() -> Error {
    Error::new(
        409,
        "version_conflict",
        "The saved comparison expired. Reopen the file.",
    )
}

pub(super) fn offset(req: &Call) -> Result<usize> {
    req.query.get("offset").map_or(Ok(0), |v| {
        v.parse().map_err(|_| Error::invalid("Invalid offset."))
    })
}

impl ChangeDocuments {
    pub(super) async fn permit(&self) -> Result<tokio::sync::OwnedSemaphorePermit> {
        Arc::clone(&self.permits)
            .acquire_owned()
            .await
            .map_err(|_| Error::unavailable())
    }

    pub(super) fn stats(
        &self,
        key: String,
        read: impl FnOnce() -> Option<(Vec<u8>, Vec<u8>)>,
    ) -> std::result::Result<Counts, &'static str> {
        if let Ok(cache) = self.stats.lock()
            && let Some((_, value)) = cache.iter().find(|(k, _)| *k == key)
        {
            return Ok(*value);
        }
        let (a, b) = read().ok_or("snapshot_unavailable")?;
        let value = counts(a, b)?;
        if let Ok(mut cache) = self.stats.lock() {
            if cache.len() == 512 {
                cache.pop_front();
            }
            cache.push_back((key, value));
        }
        Ok(value)
    }

    pub(super) fn cached(&self, scope: &Value, req: &Call) -> Result<Option<Value>> {
        let Some(id) = req.query.get("document_id") else {
            if offset(req)? != 0 {
                return Err(Error::new(
                    422,
                    "invalid_request",
                    "Paging requires a document.",
                ));
            }
            return Ok(None);
        };
        let view =
            view(req)?.ok_or_else(|| Error::new(422, "invalid_request", "Choose a text view."))?;
        let offset = offset(req)?;
        let doc = self.lookup(scope, id)?.ok_or_else(expired)?;
        Ok(Some(doc.page(id, view, offset)))
    }

    fn lookup(&self, scope: &Value, token: &str) -> Result<Option<Arc<Document>>> {
        let mut entries = self.entries.lock().map_err(|_| Error::unavailable())?;
        entries.retain(|e| e.seen.elapsed() < Duration::from_secs(900));
        let Some(index) = entries
            .iter()
            .position(|e| e.token == token && e.scope == *scope)
        else {
            return Ok(None);
        };
        let mut entry = entries.remove(index).ok_or_else(expired)?;
        entry.seen = Instant::now();
        let doc = Arc::clone(&entry.doc);
        entries.push_back(entry);
        Ok(Some(doc))
    }

    // An implicit reopen still reads authorized inputs. Compare the actual
    // content outside the lock and recheck eviction before handing out a token.
    fn reopen(
        &self,
        scope: &Value,
        meta: &Value,
        a: &str,
        b: &str,
        view: &str,
    ) -> Result<Option<Value>> {
        let candidates: Vec<_> = self
            .entries
            .lock()
            .map_err(|_| Error::unavailable())?
            .iter()
            .rev()
            .filter(|e| e.scope == *scope && e.doc.ready && e.doc.meta == *meta)
            .map(|e| (e.token.clone(), Arc::clone(&e.doc)))
            .collect();
        for (token, doc) in candidates {
            if doc.left.text == a
                && doc.right.text == b
                && let Some(current) = self.lookup(scope, &token)?
            {
                return Ok(Some(current.page(&token, view, 0)));
            }
        }
        Ok(None)
    }

    pub(super) fn render(
        &self,
        scope: Value,
        req: &Call,
        mut meta: Value,
        old: Vec<u8>,
        new: Vec<u8>,
    ) -> Result<Value> {
        let view = view(req)?;
        if view.is_none() && (old.len() + new.len()) as u64 > MAX_BYTES {
            meta["omitted_reason"] = json!("size_limit");
            return Ok(meta);
        }
        let same = old == new;
        let Some((a, b)) = decode(old).zip(decode(new)) else {
            meta["binary"] = json!(true);
            meta["omitted_reason"] = json!("binary");
            return Ok(meta);
        };
        let Some(view) = view else {
            return Ok(preview(meta, a, b, same));
        };
        if let Some(page) = self.reopen(&scope, &meta, &a, &b, view)? {
            return Ok(page);
        }
        let doc = Arc::new(Document::create(a, b, meta));
        if doc.bytes() > CACHE_BYTES {
            return Err(Error::new(
                413,
                "capacity_exceeded",
                "The comparison exceeds local viewing capacity.",
            ));
        }
        let token = uuid::Uuid::new_v4().simple().to_string();
        let response = doc.page(&token, view, 0);
        let mut entries = self.entries.lock().map_err(|_| Error::unavailable())?;
        entries.retain(|e| e.seen.elapsed() < Duration::from_secs(900));
        while entries.len() >= 6
            || entries.iter().map(|e| e.doc.bytes()).sum::<usize>() + doc.bytes() > CACHE_BYTES
        {
            entries.pop_front();
        }
        entries.push_back(Entry {
            token,
            scope,
            doc,
            seen: Instant::now(),
        });
        Ok(response)
    }
}

fn view(req: &Call) -> Result<Option<&str>> {
    match req.query.get("view").map(String::as_str) {
        v @ (None | Some("diff" | "full" | "before" | "after")) => Ok(v),
        _ => Err(Error::new(422, "invalid_request", "Unknown text view.")),
    }
}

pub(super) async fn project(
    store: &ReadView,
    req: Arc<Call>,
    job: impl FnOnce(&ChangeDocuments, &Call) -> Result<Value> + Send + 'static,
) -> Result<Value> {
    let docs = Arc::clone(&store.documents);
    let permit = docs.permit().await?;
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        job(&docs, &req)
    })
    .await
    .map_err(|_| Error::unavailable())?
}
