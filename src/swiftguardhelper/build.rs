//! Embed validated release metadata in the helper at build time.

use std::path::Path;
use std::process::Command;

/// Read a numeric dotted release field and enforce its component count.
fn release_field(metadata: &Path, field: &str, components: usize) -> String {
    let output = Command::new("/usr/bin/plutil")
        .args(["-extract", field, "raw", "-o", "-"])
        .arg(metadata)
        .output()
        .expect("Read shared app release metadata using plutil");
    assert!(
        output.status.success(),
        "Cannot read shared release {field}"
    );
    let value = String::from_utf8(output.stdout).expect("UTF-8 release metadata");
    let value = value.trim();
    let parts: Vec<_> = value.split('.').collect();
    assert!(
        parts.len() == components
            && parts.iter().all(|part| {
                !part.is_empty()
                    && part.bytes().all(|byte| byte.is_ascii_digit())
                    && (part.len() == 1 || !part.starts_with('0'))
            }),
        "Invalid shared release {field}"
    );
    value.to_owned()
}

/// Generate and embed the macOS helper's shared version metadata.
fn main() {
    println!("cargo:rerun-if-changed=deployment/Info.plist");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
        let root = std::path::PathBuf::from(
            std::env::var("CARGO_MANIFEST_DIR").expect("Cargo manifest directory"),
        );
        let metadata = root.join("../swiftguard/release-metadata.json");
        println!("cargo:rerun-if-changed={}", metadata.display());
        let version = release_field(&metadata, "version", 3);
        let build = release_field(&metadata, "build", 2);
        let template = std::fs::read_to_string(root.join("deployment/Info.plist"))
            .expect("Helper metadata template");
        assert!(
            template.matches("@APP_VERSION@").count() == 1
                && template.matches("@APP_BUILD@").count() == 1,
            "Helper metadata must declare the shared release fields exactly once"
        );
        let plist =
            std::path::PathBuf::from(std::env::var("OUT_DIR").expect("Cargo output directory"))
                .join("Info.plist");
        std::fs::write(
            &plist,
            template
                .replace("@APP_VERSION@", &version)
                .replace("@APP_BUILD@", &build),
        )
        .expect("Write generated helper metadata");
        println!("cargo:rustc-env=SWIFTGUARD_VERSION={version}");
        println!("cargo:rustc-env=SWIFTGUARD_BUILD={build}");
        println!("cargo:rustc-env=SWIFTGUARD_INFO_PLIST={}", plist.display());
        println!(
            "cargo:rustc-link-arg-bin=swiftguardhelper=-Wl,-sectcreate,__TEXT,__info_plist,{}",
            plist.display()
        );
    }
}
