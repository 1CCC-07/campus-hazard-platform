fn main() {
    // 直接用 cargo 增量打包时，也要跟踪新加的脚本、样式和图片。
    println!("cargo:rerun-if-changed=../../web");
    tauri_build::build()
}
