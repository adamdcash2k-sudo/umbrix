//! `open "name"`: launch an allowlisted app or a folder under the user
//! profile (Umbrix). The brain's line names a thing, never a command: the
//! target is resolved here against a fixed allowlist and spawned directly
//! (`std::process::Command`, no shell), so shell metacharacters, arbitrary
//! executable paths and folders outside the profile are refused with
//! `open_not_found` (the protocol's recoverable refusal) before anything
//! runs. Dry-run resolves and plans the same target without spawning it;
//! acting modes reach here only through the session's mode gate (drive
//! needs the person's LIVE consent, background stays on its bound app,
//! guide never acts).
//!
//! Resolution is pure apart from one check: a bare name that is no
//! allowlisted app or known folder counts as a folder only when that folder
//! really exists under the profile, so `open "Spotify"` is refused instead
//! of planning a folder that is not there. Whether an allowlisted app is
//! installed at one of its known paths is checked by the launcher, which
//! spawns the first candidate that exists.

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use crate::backend::Launcher;

/// Where known apps and the user profile live. From the environment on
/// Windows; injected in tests.
#[derive(Debug, Clone)]
pub struct OpenEnv {
    pub home: Option<PathBuf>,
    pub system_root: String,
    pub program_files: String,
    pub program_files_x86: String,
    pub local_app_data: Option<String>,
}

impl OpenEnv {
    pub fn from_env() -> Self {
        let var = |name: &str| std::env::var(name).ok().filter(|v| !v.trim().is_empty());
        let home = var("USERPROFILE").or_else(|| var("HOME")).map(PathBuf::from);
        OpenEnv {
            local_app_data: var("LOCALAPPDATA").or_else(|| {
                home.as_ref()
                    .map(|h| format!("{}\\AppData\\Local", h.to_string_lossy().trim_end_matches(['\\', '/'])))
            }),
            home,
            system_root: var("SystemRoot").or_else(|| var("WINDIR")).unwrap_or_else(|| "C:\\Windows".into()),
            program_files: var("ProgramFiles").unwrap_or_else(|| "C:\\Program Files".into()),
            program_files_x86: var("ProgramFiles(x86)").unwrap_or_else(|| "C:\\Program Files (x86)".into()),
        }
    }
}

/// A resolved `open` target: what the launcher may spawn, nothing else.
#[derive(Debug, Clone, PartialEq)]
pub enum OpenTarget {
    App {
        /// Canonical allowlist id, e.g. "notepad".
        id: &'static str,
        /// Display name reported as `observed.opened_app`.
        name: &'static str,
        /// Known install paths, first existing one wins.
        candidates: Vec<PathBuf>,
    },
    Folder {
        /// Profile-relative label for plans and errors (never a full path
        /// on the wire).
        label: String,
        path: PathBuf,
    },
}

impl OpenTarget {
    /// `observed.open` in the protocol: "app" or "folder".
    pub fn kind(&self) -> &'static str {
        match self {
            OpenTarget::App { .. } => "app",
            OpenTarget::Folder { .. } => "folder",
        }
    }

    /// The dry-run plan line.
    pub fn describe(&self) -> String {
        match self {
            OpenTarget::App { id, .. } => format!("open {id}"),
            OpenTarget::Folder { label, .. } => format!("open folder {label}"),
        }
    }
}

const ALLOWED: &str = "open only allows notepad, calculator, paint, explorer, chrome, edge, \
                       reaper, or a folder under your user profile";

fn refused(why: &str) -> String {
    format!("open_not_found: {why}; {ALLOWED}")
}

/// Lowercase, `.exe` and separator noise removed: "File Explorer",
/// "file-explorer" and "explorer.exe" all read as one key.
fn normalize(name: &str) -> String {
    let lower = name.trim().to_lowercase();
    let lower = lower.strip_suffix(".exe").unwrap_or(&lower);
    lower
        .replace(['-', '_'], " ")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

/// The allowlist id a name means, under any alias, or None.
fn app_id(key: &str) -> Option<&'static str> {
    Some(match key {
        "notepad" | "windows notepad" => "notepad",
        "calculator" | "calc" | "windows calculator" => "calculator",
        "paint" | "ms paint" | "mspaint" | "microsoft paint" => "paint",
        "explorer" | "file explorer" | "windows explorer" => "explorer",
        "chrome" | "google chrome" => "chrome",
        "edge" | "microsoft edge" | "msedge" => "edge",
        "reaper" => "reaper",
        _ => return None,
    })
}

/// What a name means for the Private-mode target check: the allowlist id
/// when it has one, else its normalized form ("FixtureApp" is
/// "fixtureapp", and only that same name may be opened in its session).
pub fn canonical_key(name: &str) -> String {
    let key = normalize(name);
    let key = strip_suffix_word(&key, &["app", "application"]);
    app_id(key).map(str::to_string).unwrap_or_else(|| key.to_string())
}

fn strip_suffix_word<'a>(key: &'a str, words: &[&str]) -> &'a str {
    for word in words {
        if let Some(base) = key.strip_suffix(word).and_then(|b| b.strip_suffix(' ')) {
            return base;
        }
    }
    key
}

fn join(root: &str, rest: &str) -> PathBuf {
    PathBuf::from(format!("{}\\{}", root.trim_end_matches(['\\', '/']), rest))
}

fn app(id: &'static str, env: &OpenEnv) -> OpenTarget {
    let sys32 = |exe: &str| join(&env.system_root, &format!("System32\\{exe}"));
    let (name, candidates) = match id {
        "notepad" => ("Notepad", vec![sys32("notepad.exe"), join(&env.system_root, "notepad.exe")]),
        "calculator" => ("Calculator", vec![sys32("calc.exe")]),
        "paint" => ("Paint", vec![sys32("mspaint.exe")]),
        "explorer" => ("File Explorer", vec![join(&env.system_root, "explorer.exe")]),
        "chrome" => {
            let mut v = vec![
                join(&env.program_files, "Google\\Chrome\\Application\\chrome.exe"),
                join(&env.program_files_x86, "Google\\Chrome\\Application\\chrome.exe"),
            ];
            if let Some(local) = &env.local_app_data {
                v.push(join(local, "Google\\Chrome\\Application\\chrome.exe"));
            }
            ("Google Chrome", v)
        }
        "edge" => (
            "Microsoft Edge",
            vec![
                join(&env.program_files_x86, "Microsoft\\Edge\\Application\\msedge.exe"),
                join(&env.program_files, "Microsoft\\Edge\\Application\\msedge.exe"),
            ],
        ),
        "reaper" => {
            let mut v = vec![
                join(&env.program_files, "REAPER\\reaper.exe"),
                join(&env.program_files_x86, "REAPER\\reaper.exe"),
            ];
            if let Some(local) = &env.local_app_data {
                v.push(join(local, "Programs\\REAPER\\reaper.exe"));
            }
            // REAPER is often installed portable or on a second drive
            // (Adam's is E:\Program Files\reaper.exe): probe the known
            // shapes on every drive letter; the launcher spawns only a
            // path that exists.
            for drive in 'C'..='Z' {
                v.push(PathBuf::from(format!("{drive}:\\Program Files\\REAPER\\reaper.exe")));
                v.push(PathBuf::from(format!("{drive}:\\Program Files\\reaper.exe")));
                v.push(PathBuf::from(format!("{drive}:\\REAPER\\reaper.exe")));
            }
            ("REAPER", v)
        }
        _ => unreachable!("app_id only returns allowlisted ids"),
    };
    OpenTarget::App { id, name, candidates }
}

/// Known profile folders by name: key -> subfolder ("" is the profile).
fn known_folder(key: &str) -> Option<&'static str> {
    Some(match key {
        "documents" | "my documents" => "Documents",
        "downloads" => "Downloads",
        "desktop" => "Desktop",
        "pictures" | "my pictures" => "Pictures",
        "music" | "my music" => "Music",
        "videos" | "my videos" => "Videos",
        "home" | "profile" | "user profile" => "",
        _ => return None,
    })
}

const EXECUTABLE_EXTS: [&str; 10] = ["exe", "bat", "cmd", "ps1", "msi", "lnk", "url", "com", "scr", "jar"];

fn has_executable_ext(path: &str) -> bool {
    let last = path.rsplit(['\\', '/']).next().unwrap_or(path);
    last.rsplit_once('.')
        .is_some_and(|(_, ext)| EXECUTABLE_EXTS.contains(&ext.to_lowercase().as_str()))
}

/// A folder under the profile from profile-relative components, or None
/// when a component tries to leave it (`..`, a drive, a colon).
fn folder_under(home: &Path, components: &[&str], label: String) -> Option<OpenTarget> {
    let mut path = home.to_path_buf();
    for component in components {
        if component.is_empty() || *component == "." {
            continue;
        }
        if *component == ".." || component.contains(':') {
            return None;
        }
        path.push(component);
    }
    Some(OpenTarget::Folder { label, path })
}

/// Resolve the brain's `open` target against the allowlist. Pure but for
/// the bare-name folder check noted above; existence of the resolved app
/// or folder is the launcher's check, so dry-run plans on any machine.
pub fn resolve(target: &str, env: &OpenEnv) -> Result<OpenTarget, String> {
    let name = target.trim();
    // No shell ever runs this, and still: metacharacters are refused
    // outright, so a name can never become a command by another route.
    if name.is_empty()
        || name.chars().any(|c| c.is_control() || "&|;<>^%$`\"".contains(c))
    {
        return Err(refused("that name cannot be opened"));
    }
    if name.contains("://") || name.to_lowercase().starts_with("mailto:") {
        return Err(refused("links cannot be opened by this client"));
    }
    let key = normalize(name);
    let app_key = strip_suffix_word(&key, &["app", "application"]);
    if let Some(id) = app_id(app_key) {
        return Ok(app(id, env));
    }
    let home = env
        .home
        .as_deref()
        .ok_or_else(|| refused("no user profile is known on this computer"))?;
    let folder_key = strip_suffix_word(&key, &["folder"]);
    if let Some(sub) = known_folder(folder_key) {
        let label = if sub.is_empty() { "home".to_string() } else { sub.to_string() };
        let components: Vec<&str> = if sub.is_empty() { Vec::new() } else { vec![sub] };
        return folder_under(home, &components, label).ok_or_else(|| refused("that folder is outside your user profile"));
    }
    let path_like = name.contains(['\\', '/']) || has_executable_ext(name);
    if path_like {
        // An exact allowlisted install path is that app; every other
        // executable path is refused, however it is spelled.
        if has_executable_ext(name) {
            let spelled = name.replace('/', "\\").to_lowercase();
            for id in ["notepad", "calculator", "paint", "explorer", "chrome", "edge", "reaper"] {
                if let OpenTarget::App { candidates, .. } = app(id, env)
                    && candidates
                        .iter()
                        .any(|c| c.to_string_lossy().replace('/', "\\").to_lowercase() == spelled)
                {
                    return Ok(app(id, env));
                }
            }
            return Err(refused("executable paths cannot be opened"));
        }
        return folder_path(name, home).ok_or_else(|| refused("that folder is outside your user profile"));
    }
    // A bare name: a folder directly under the profile, when it is one.
    let candidate = home.join(name);
    if candidate.is_dir() {
        return Ok(OpenTarget::Folder {
            label: name.to_string(),
            path: candidate,
        });
    }
    Err(refused(&format!("no app or folder named {name:?}")))
}

/// A path-like folder target: `~/Documents`, `Documents\Knightmare`, or an
/// absolute path inside the profile. UNC paths and anything outside the
/// profile are None.
fn folder_path(name: &str, home: &Path) -> Option<OpenTarget> {
    if name.starts_with("\\\\") || name.starts_with("//") {
        return None;
    }
    if let Some(rest) = name.strip_prefix("~/").or_else(|| name.strip_prefix("~\\")) {
        let components: Vec<&str> = rest.split(['\\', '/']).collect();
        return folder_under(home, &components, rest.replace('\\', "/"));
    }
    // A Windows drive path: compare against the profile as text, case
    // insensitively (c:\\users\\adam is the profile), on Windows and off.
    let bytes = name.as_bytes();
    if bytes.len() >= 3 && bytes[1] == b':' && (bytes[2] == b'\\' || bytes[2] == b'/') {
        let spelled = name.replace('/', "\\").to_lowercase();
        let home_spelled = home.to_string_lossy().replace('/', "\\").to_lowercase();
        if !spelled.starts_with(&home_spelled)
            || spelled.as_bytes().get(home_spelled.len()) != Some(&b'\\')
        {
            return None;
        }
        // Slice the original spelling, so the label keeps its case.
        let rest = name.get(home_spelled.len() + 1..)?;
        let components: Vec<&str> = rest.split('\\').collect();
        return folder_under(home, &components, rest.replace('\\', "/"));
    }
    // Native absolute path (unix): inside the profile by components.
    let path = Path::new(name);
    if path.is_absolute() {
        let rel = path.strip_prefix(home).ok()?;
        let label = if rel.as_os_str().is_empty() {
            "home".to_string()
        } else {
            rel.to_string_lossy().replace('\\', "/")
        };
        let components: Vec<String> = rel
            .components()
            .map(|c| c.as_os_str().to_string_lossy().into_owned())
            .collect();
        let refs: Vec<&str> = components.iter().map(String::as_str).collect();
        return folder_under(home, &refs, label);
    }
    if name.starts_with(['\\', '/']) {
        return None;
    }
    let components: Vec<&str> = name.split(['\\', '/']).collect();
    folder_under(home, &components, name.replace('\\', "/"))
}

/// The real launcher: spawn the resolved program directly, no shell, no
/// console window of its own. Folders open in Explorer (xdg-open off
/// Windows). The child is detached; its window is the person's to use.
#[derive(Debug, Default)]
pub struct SystemLauncher;

impl Launcher for SystemLauncher {
    fn launch(&mut self, target: &OpenTarget) -> Result<&'static str, String> {
        match target {
            OpenTarget::App { name, candidates, .. } => {
                let Some(program) = candidates.iter().find(|c| c.is_file()) else {
                    return Err(format!(
                        "open_not_found: {name} is not installed at any known path; {ALLOWED}"
                    ));
                };
                spawn(&mut Command::new(program)).map_err(|e| format!("open_failed: could not open {name}: {e}"))?;
                Ok("launch")
            }
            OpenTarget::Folder { label, path } => {
                if !path.is_dir() {
                    return Err(format!(
                        "open_not_found: folder {label:?} does not exist under your user profile"
                    ));
                }
                #[cfg(windows)]
                let mut cmd = {
                    let mut cmd = Command::new(join(
                        &OpenEnv::from_env().system_root,
                        "explorer.exe",
                    ));
                    cmd.arg(path);
                    cmd
                };
                #[cfg(not(windows))]
                let mut cmd = {
                    let mut cmd = Command::new("xdg-open");
                    cmd.arg(path);
                    cmd
                };
                spawn(&mut cmd).map_err(|e| format!("open_failed: could not open folder {label:?}: {e}"))?;
                Ok("launch")
            }
        }
    }
}

fn spawn(cmd: &mut Command) -> std::io::Result<()> {
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // No console window flashes for a GUI app or Explorer.
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.spawn().map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env() -> OpenEnv {
        OpenEnv {
            home: Some(PathBuf::from("C:\\Users\\Adam")),
            system_root: "C:\\Windows".into(),
            program_files: "C:\\Program Files".into(),
            program_files_x86: "C:\\Program Files (x86)".into(),
            local_app_data: Some("C:\\Users\\Adam\\AppData\\Local".into()),
        }
    }

    fn app_candidates(target: &OpenTarget) -> Vec<String> {
        match target {
            OpenTarget::App { candidates, .. } => {
                candidates.iter().map(|c| c.to_string_lossy().into_owned()).collect()
            }
            other => panic!("not an app: {other:?}"),
        }
    }

    #[test]
    fn allowlisted_apps_resolve_to_known_paths_under_any_alias() {
        let e = env();
        for (said, id, first) in [
            ("notepad", "notepad", "C:\\Windows\\System32\\notepad.exe"),
            ("Notepad", "notepad", "C:\\Windows\\System32\\notepad.exe"),
            ("notepad.exe", "notepad", "C:\\Windows\\System32\\notepad.exe"),
            ("Calculator", "calculator", "C:\\Windows\\System32\\calc.exe"),
            ("calc", "calculator", "C:\\Windows\\System32\\calc.exe"),
            ("Paint", "paint", "C:\\Windows\\System32\\mspaint.exe"),
            ("File Explorer", "explorer", "C:\\Windows\\explorer.exe"),
            ("explorer", "explorer", "C:\\Windows\\explorer.exe"),
            ("Chrome", "chrome", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"),
            ("Google Chrome", "chrome", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"),
            ("Edge", "edge", "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"),
            ("Microsoft Edge", "edge", "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"),
            ("REAPER", "reaper", "C:\\Program Files\\REAPER\\reaper.exe"),
        ] {
            let target = resolve(said, &e).unwrap_or_else(|err| panic!("{said}: {err}"));
            match &target {
                OpenTarget::App { id: got, .. } => assert_eq!(*got, id, "{said}"),
                other => panic!("{said}: {other:?}"),
            }
            assert_eq!(app_candidates(&target)[0], first, "{said}");
            assert_eq!(target.kind(), "app");
        }
        // Adam's REAPER lives on the second drive; it is a candidate.
        let reaper = resolve("reaper", &e).unwrap();
        assert!(
            app_candidates(&reaper).contains(&"E:\\Program Files\\reaper.exe".to_string()),
            "{reaper:?}"
        );
    }

    #[test]
    fn folders_resolve_under_the_profile_only() {
        let e = env();
        for (said, label) in [
            ("Downloads", "Downloads"),
            ("downloads folder", "Downloads"),
            ("Documents", "Documents"),
            ("home", "home"),
            ("Documents\\Knightmare", "Documents/Knightmare"),
            ("Documents/Knightmare", "Documents/Knightmare"),
            ("~/Pictures", "Pictures"),
            ("C:\\Users\\Adam\\Documents\\Knightmare", "Documents/Knightmare"),
            ("c:\\users\\adam\\downloads", "downloads"),
        ] {
            let target = resolve(said, &e).unwrap_or_else(|err| panic!("{said}: {err}"));
            match &target {
                OpenTarget::Folder { label: got, path } => {
                    assert_eq!(got, label, "{said}");
                    assert!(
                        path.to_string_lossy().to_lowercase().starts_with("c:\\users\\adam"),
                        "{said}: {path:?}"
                    );
                }
                other => panic!("{said}: {other:?}"),
            }
            assert_eq!(target.kind(), "folder");
        }
    }

    #[test]
    fn everything_else_is_refused_before_anything_runs() {
        let e = env();
        for said in [
            "Spotify",
            "cmd",
            "powershell",
            "notepad & calc",
            "notepad; calc",
            "notepad | calc",
            "$(calc)",
            "%SystemRoot%\\System32\\calc.exe",
            "C:\\Windows\\System32\\cmd.exe",
            "C:\\Users\\Adam\\evil.exe",
            "evil.bat",
            "..\\..\\Windows",
            "Documents\\..\\..\\Windows",
            "C:\\Windows",
            "C:\\Users\\SomeoneElse\\Documents",
            "\\\\server\\share",
            "https://example.com",
            "mailto:someone@example.com",
            "",
        ] {
            let err = resolve(said, &e).unwrap_err();
            assert!(err.starts_with("open_not_found: "), "{said:?}: {err}");
        }
        // An exact allowlisted path is that app, spelled any case.
        let target = resolve("c:\\windows\\system32\\NOTEPAD.EXE", &e).unwrap();
        assert_eq!(target.describe(), "open notepad");
    }

    #[test]
    fn a_bare_name_is_a_profile_folder_only_when_it_exists() {
        let home = std::env::temp_dir().join(format!("umbrix-open-test-{}", std::process::id()));
        std::fs::create_dir_all(home.join("Knightmare")).unwrap();
        let e = OpenEnv {
            home: Some(home.clone()),
            ..env()
        };
        let target = resolve("Knightmare", &e).unwrap();
        assert_eq!(target.describe(), "open folder Knightmare");
        assert!(resolve("NoSuchFolder", &e).is_err());
        std::fs::remove_dir_all(&home).unwrap();
    }

    #[test]
    fn canonical_keys_match_aliases_to_the_bound_app() {
        assert_eq!(canonical_key("File Explorer"), canonical_key("explorer.exe"));
        assert_eq!(canonical_key("REAPER"), "reaper");
        assert_eq!(canonical_key("FixtureApp"), "fixtureapp");
        assert_ne!(canonical_key("Notepad"), canonical_key("Downloads"));
    }
}
