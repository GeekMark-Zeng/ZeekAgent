//! Walk only the admitted view. Parse ignore patterns from checked file handles;
//! the process working directory and the user's global Git configuration are never consulted.

use ignore::gitignore::{Gitignore, GitignoreBuilder};

use super::snapshot::InputFilter;
use super::{DirectoryEntry, Files, Guard, OpenAs};
use crate::{Error, MAX_FILE_BYTES, Result};

pub(super) fn patterns(lines: &str) -> Result<Gitignore> {
    let mut builder = GitignoreBuilder::new(".");
    for rule in lines.lines() {
        builder
            .add_line(None, rule)
            .map_err(|_| Error::Invalid("Invalid Git ignore rule."))?;
    }
    builder
        .build()
        .map_err(|_| Error::Invalid("Invalid Git ignore rules."))
}

pub(super) fn relative<'a>(path: &'a str, root: &str) -> Option<&'a str> {
    if root == "." {
        Some(path)
    } else if path == root {
        Some("")
    } else {
        path.strip_prefix(root)?.strip_prefix('/')
    }
}

#[derive(Default)]
pub(super) struct Inventory {
    pub directories: Vec<String>,
    pub files: Vec<DirectoryEntry>,
}

struct Walker<'a> {
    source: &'a Files,
    selected: &'a str,
    count: usize,
    ignore_bytes: usize,
    mode: Walk<'a>,
    policies: Vec<(String, Gitignore)>,
    found: Inventory,
}

#[derive(Clone, Copy)]
pub(super) enum Walk<'a> {
    Search,
    Inputs(&'a InputFilter),
    Private,
}

pub(super) fn scan(
    source: &Files,
    selected: &str,
    mode: Walk<'_>,
    mut check: impl FnMut() -> Result<()>,
) -> Result<Inventory> {
    let mut walker = Walker {
        source,
        selected,
        mode,
        count: 0,
        ignore_bytes: 0,
        policies: Vec::new(),
        found: Inventory::default(),
    };
    walker.directory(".", &mut check)?;
    walker.found.directories.sort_unstable();
    Ok(walker.found)
}

impl Walker<'_> {
    fn directory(&mut self, logical: &str, check: &mut impl FnMut() -> Result<()>) -> Result<()> {
        if logical.split('/').count() > 64 {
            return Err(Error::FileLimit);
        }
        check()?;
        let guard = Guard::open(
            &self.source.root,
            &self.source.denied,
            logical,
            true,
            OpenAs::Metadata,
        )?;
        let entries = self.source.entries(logical, &guard, &mut self.count)?;
        if !matches!(self.mode, Walk::Search)
            && (logical != "." || matches!(self.mode, Walk::Private))
        {
            match guard.path.join(".git").symlink_metadata() {
                Ok(_) => return Err(Error::FileScope),
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => (),
                Err(err) => return Err(err.into()),
            }
        }
        let depth = self.policies.len();
        // A private copy must be verified in full. A generated ignore rule can never
        // hide an extra file from the closing inventory.
        if !matches!(self.mode, Walk::Private)
            && let Some(ignore) = entries.iter().find(|e| {
                e.path.rsplit('/').next() == Some(".gitignore")
                    && !matches!(self.mode,Walk::Inputs(filter) if filter.excluded(&e.path))
            })
        {
            if ignore.kind != "file" {
                return Err(Error::FileScope);
            }
            check()?;
            let data = Guard::open(
                &self.source.root,
                &self.source.denied,
                &ignore.path,
                false,
                OpenAs::Read,
            )?
            .bytes()?;
            self.ignore_bytes += data.len();
            if self.ignore_bytes > MAX_FILE_BYTES {
                return Err(Error::FileLimit);
            }
            let text = std::str::from_utf8(&data)
                .map_err(|_| Error::Invalid("Expected UTF-8 ignore rules."))?;
            self.policies.push((
                logical.into(),
                patterns(text.trim_start_matches('\u{feff}'))?,
            ));
        }
        let mut descend = Vec::new();
        for entry in entries {
            let folder = entry.kind == "directory";
            let visible = relative(&entry.path, self.selected).is_some();
            if !visible && !(folder && relative(self.selected, &entry.path).is_some()) {
                continue;
            }
            let ignored = self.policies.iter().rev().find_map(|(base, rules)| {
                let decision = rules.matched(relative(&entry.path, base)?, folder);
                (!decision.is_none()).then(|| decision.is_ignore())
            }) == Some(true);
            let skip = match self.mode {
                Walk::Search => ignored,
                Walk::Inputs(filter) => filter.skip(&entry.path, folder, ignored),
                Walk::Private => false,
            };
            if skip {
                continue;
            }
            match entry.kind {
                "directory" => {
                    if visible {
                        self.found.directories.push(entry.path.clone());
                    }
                    descend.push(entry.path);
                }
                "file" if visible => self.found.files.push(entry),
                _ if !matches!(self.mode, Walk::Search) => return Err(Error::FileScope),
                _ => (),
            }
        }
        drop(guard);
        for path in descend {
            self.directory(&path, check)?;
        }
        self.policies.truncate(depth);
        Ok(())
    }
}
