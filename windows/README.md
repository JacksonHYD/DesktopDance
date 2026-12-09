# 从源码构建 · Build from source

[简体中文](../README.md) · [English](../README.en.md)

使用 .NET 8 SDK。在仓库根目录运行以下命令生成 Windows x64 便携 EXE。 / With the .NET 8 SDK, run this from the repository root to build the portable Windows x64 EXE.

```powershell
dotnet publish windows/DesktopDance.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=none -p:IncludeNaiwaSound=false -o publish
```

发布文件 / Published executable: `publish/DesktopDance.exe`.

[测试说明 / Tests](TESTING.md) · [第三方声明 / Third-party notices](../THIRD-PARTY-NOTICES.md)
