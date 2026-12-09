# Windows 测试 · Windows tests

- `DesktopDance.exe --logic-selftest selftest-out` 验证内置笑声、描边动作、图标数量和节拍。 / Checks the embedded soundtrack, choreography, icon counts, and beat detection.
- `DesktopDance.exe --selftest selftest-out` 另保存离屏渲染和中英文面板报告。 / Also saves offscreen renders and panel reports in both languages.
- `DesktopDance.exe --livetest livetest-out` 打开实际窗口并测试开始、暂停、速度、大小、数量、音频、语言和桌面恢复。 / Opens the app and exercises startup, pause, speed, size, count, audio, language, and desktop restoration.

[GitHub Actions](../.github/workflows/windows-build.yml) 在 Windows 环境运行构建和实跑。 / GitHub Actions runs the build and live tests on Windows.
