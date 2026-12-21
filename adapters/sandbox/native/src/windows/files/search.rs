use std::io;

use ignore::gitignore::Gitignore;
use regex::{Regex, RegexBuilder};
use serde::Serialize;
use zeekagent_security::{Authority, AuthorizedAction, Effect, ProposedAction};

use super::{Files, Guard, OpenAs, Prepared, tree};
use crate::{Error, MAX_FILE_BYTES, Result, StopToken};

const MAX_INPUT: u64 = 128 * 1024 * 1024;
const MAX_OUTPUT: usize = 64 * 1024;

#[derive(Serialize)]
pub enum SearchQuery {
    Files {
        pattern: String,
    },
    Content {
        pattern: String,
        regex: bool,
        case_sensitive: bool,
    },
}

#[derive(Debug, Serialize)]
pub struct ContentHit {
    pub path: String,
    pub line_number: usize,
    pub text: String,
    pub line_truncated: bool,
}

#[derive(Debug, Serialize)]
#[serde(untagged)]
pub enum SearchResult {
    Files {
        paths: Vec<String>,
        truncated: bool,
    },
    Content {
        matches: Vec<ContentHit>,
        search_mode: &'static str,
        case_sensitive: bool,
        truncated: bool,
        backend: &'static str,
        binary_source: Option<String>,
        diagnostics: Vec<String>,
        skipped_large_files: usize,
        skipped_non_text_matches: usize,
        max_file_bytes: usize,
        max_input_bytes: u64,
        eligible_files: usize,
    },
}

enum Matcher {
    Paths(Gitignore),
    Text {
        matcher: Regex,
        regex: bool,
        case_sensitive: bool,
        possible_expression: bool,
    },
}

pub struct PreparedSearch {
    source: Prepared,
    directory: bool,
    matcher: Matcher,
    limit: usize,
}

impl Files {
    pub fn prepare_search(
        &self,
        path: &str,
        query: SearchQuery,
        limit: usize,
    ) -> Result<PreparedSearch> {
        if !(1..=1000).contains(&limit) {
            return Err(Error::FileLimit);
        }
        let (tool, matcher) = match &query {
            SearchQuery::Files { pattern } => {
                if pattern.starts_with(['!', '#']) || !valid(pattern, 1024) {
                    return Err(Error::Invalid("Expected one positive file pattern."));
                }
                ("search_files", Matcher::Paths(tree::patterns(pattern)?))
            }
            SearchQuery::Content {
                pattern,
                regex,
                case_sensitive,
            } => {
                if !valid(pattern, 4096) {
                    return Err(Error::Invalid("Expected a single-line search expression."));
                }
                let expression = if *regex {
                    pattern.clone()
                } else {
                    regex::escape(pattern)
                };
                let matcher = RegexBuilder::new(&expression)
                    .case_insensitive(!case_sensitive)
                    .size_limit(4 * 1024 * 1024)
                    .build()
                    .map_err(|_| Error::Invalid("Invalid or unsupported regular expression."))?;
                let possible_expression = ["|", ".*", "(?:", "(?", r"\b", r"\d", r"\s"]
                    .iter()
                    .any(|p| pattern.contains(p));
                (
                    "search_content",
                    Matcher::Text {
                        matcher,
                        regex: *regex,
                        case_sensitive: *case_sensitive,
                        possible_expression,
                    },
                )
            }
        };
        let guard = if self.scope.visible_directory(path) {
            Guard::open(&self.root, &self.denied, path, true, OpenAs::Metadata)
        } else {
            Err(Error::FileScope)
        };
        let (directory, guard) = match guard {
            Ok(guard) => (true, guard),
            Err(_) if matches!(query, SearchQuery::Content { .. }) && self.scope.readable(path) => {
                let direct = Guard::open(&self.root, &self.denied, path, false, OpenAs::Metadata)?;
                if direct.existing().is_none() {
                    return Err(io::Error::from(io::ErrorKind::NotFound).into());
                }
                (false, direct)
            }
            Err(err) => return Err(err),
        };
        let source = self.prepare(path, guard, tool, Effect::FileRead, (query, limit))?;
        Ok(PreparedSearch {
            source,
            directory,
            matcher,
            limit,
        })
    }
}

fn valid(pattern: &str, max: usize) -> bool {
    !pattern.is_empty() && !pattern.contains(['\r', '\n', '\0']) && pattern.chars().count() <= max
}

impl PreparedSearch {
    pub fn action(&self) -> &ProposedAction {
        &self.source.action
    }

    pub fn search(
        self,
        grant: AuthorizedAction,
        stop: &StopToken,
        mut live: impl FnMut() -> io::Result<Authority>,
    ) -> Result<SearchResult> {
        let mut check = || -> Result<()> {
            if stop.is_cancelled() {
                return Err(Error::Cancelled);
            }
            grant.verify(&live()?, self.action())?;
            Ok(())
        };
        check()?;
        let _guard = self.source.reopen(self.directory, OpenAs::Metadata)?;
        let mut inventory = tree::scan(
            &self.source.files,
            &self.source.path,
            tree::Walk::Search,
            &mut check,
        )?;
        let result = match &self.matcher {
            Matcher::Paths(pattern) => {
                let mut paths = Vec::new();
                let mut size = 0;
                let mut truncated = false;
                for item in inventory.files {
                    let relative =
                        tree::relative(&item.path, &self.source.path).ok_or(Error::FileScope)?;
                    if pattern.matched(relative, false).is_ignore() {
                        size += item.path.len();
                        if paths.len() == self.limit || size > MAX_OUTPUT {
                            truncated = true;
                            break;
                        }
                        paths.push(item.path);
                    }
                }
                SearchResult::Files { paths, truncated }
            }
            Matcher::Text {
                matcher,
                regex,
                case_sensitive,
                possible_expression,
            } => {
                inventory.files.sort_unstable_by(|a, b| a.path.cmp(&b.path));
                let mut skipped_large_files = 0;
                let mut skipped_non_text_matches = 0;
                let mut input = 0u64;
                for item in &inventory.files {
                    if item.size > MAX_FILE_BYTES as u64 {
                        skipped_large_files += 1;
                        continue;
                    }
                    input += item.size;
                    if input > MAX_INPUT {
                        return Err(Error::FileLimit);
                    }
                }
                let eligible_files = inventory.files.len() - skipped_large_files;
                let mut matches = Vec::new();
                let mut size = 0usize;
                let mut truncated = false;
                for item in inventory.files {
                    if item.size > MAX_FILE_BYTES as u64 {
                        continue;
                    }
                    check()?;
                    let source = &self.source.files;
                    let guard = Guard::open(
                        &source.root,
                        &source.denied,
                        &item.path,
                        false,
                        OpenAs::Read,
                    )?;
                    let data = guard.bytes()?;
                    if data.len() as u64 != item.size {
                        return Err(Error::FileConflict);
                    }
                    let Ok(text) = std::str::from_utf8(&data) else {
                        skipped_non_text_matches += 1;
                        continue;
                    };
                    if text.contains('\0') {
                        skipped_non_text_matches += 1;
                        continue;
                    }
                    for (i, line) in text.trim_start_matches('\u{feff}').lines().enumerate() {
                        if stop.is_cancelled() {
                            return Err(Error::Cancelled);
                        }
                        if !matcher.is_match(line) {
                            continue;
                        }
                        let prefix: String = line.chars().take(512).collect();
                        let hit = ContentHit {
                            path: item.path.clone(),
                            line_number: i + 1,
                            line_truncated: line.len() > prefix.len(),
                            text: prefix,
                        };
                        size += serde_json::to_vec(&hit).map_err(io::Error::other)?.len();
                        if matches.len() == self.limit || size > MAX_OUTPUT {
                            truncated = true;
                            break;
                        }
                        matches.push(hit);
                    }
                    if truncated {
                        break;
                    }
                }
                let mut diagnostics = Vec::new();
                if !*regex && *possible_expression && matches.is_empty() {
                    diagnostics.push(
                        "No literal matches. Enable regex to search with an expression.".into(),
                    );
                }
                SearchResult::Content {
                    matches,
                    case_sensitive: *case_sensitive,
                    search_mode: if *regex { "regex" } else { "literal" },
                    truncated,
                    backend: "rust_regex",
                    binary_source: None,
                    diagnostics,
                    skipped_large_files,
                    skipped_non_text_matches,
                    max_file_bytes: MAX_FILE_BYTES,
                    max_input_bytes: MAX_INPUT,
                    eligible_files,
                }
            }
        };
        grant.consume(&live()?, self.action())?;
        Ok(result)
    }
}
