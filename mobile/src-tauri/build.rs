fn main() {
    // Android 15+ devices may use 16 KB memory pages: a native library whose LOAD
    // segments are only 4 KB aligned cannot be loaded there. Link the 64-bit Android
    // libraries 16 KB aligned (in build.rs because the Tauri CLI sets RUSTFLAGS,
    // which would override a .cargo/config.toml).
    let os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let bits = std::env::var("CARGO_CFG_TARGET_POINTER_WIDTH").unwrap_or_default();
    if os == "android" && bits == "64" {
        println!("cargo:rustc-link-arg=-Wl,-z,max-page-size=16384");
        println!("cargo:rustc-link-arg=-Wl,-z,common-page-size=16384");
    }
    tauri_build::build()
}
