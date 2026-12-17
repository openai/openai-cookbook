# macOS sandbox

[Run the application-managed example](application_managed/README.md) to start
`codex exec-server` on a Mac, attach MobileBuildMCP over stdio, and ask the
agent to build and test an iOS project.

[MobileBuildMCP](https://github.com/getsentry/MobileBuildMCP) is the current
name of XcodeBuildMCP. It provides Xcode build, test, and Simulator tools.

This example requires a Mac with Xcode. It does not include a webhook
controller. Any Mac that meets the prerequisites works; hosted Macs are also
available at [macswarm.com](https://macswarm.com).
