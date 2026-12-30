// Windows 桌面版（Rust + Tauri v2）。前端复用仓库根 web/ 下的全新网页版。
// 发布构建时隐藏控制台窗口。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    campus_hazard_desktop_lib::run()
}
