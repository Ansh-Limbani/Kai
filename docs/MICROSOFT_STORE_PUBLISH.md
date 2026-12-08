# Publishing KAI Desktop to the Microsoft Store (and Sideloading)

KAI includes a ready-to-submit Windows **MSIX** packaging pipeline (`tools/Build-MSIX.ps1` + `packaging/msix/AppxManifest.xml.template`).

## 1. Local Build Outputs

Running:
```powershell
powershell -ExecutionPolicy Bypass -File tools\Publish-KAI.ps1
```
produces inside `release\`:
- `KAI-Desktop-Windows.zip` — Self-contained portable download (requires no Python or installer).
- `KAI-Setup-Windows-x64.exe` — Standard Windows NSIS installer with bundled Python runtime.
- `KAI-Desktop-Windows-x64.msix` — Unsigned MSIX ready for Microsoft Partner Center submission (Microsoft Store signs with its store certificate on publish).
- `KAI-Desktop-Windows-x64-sideload.msix` + `KAI-DevTest.cer` — Self-signed MSIX for direct testing on Windows PCs.

## 2. Microsoft Partner Center Submission Steps

1. Sign in to [Microsoft Partner Center](https://partner.microsoft.com/dashboard) and reserve your app name (e.g. **KAI Desktop**).
2. In **Product identity** in Partner Center, copy your assigned:
   - `Package/Identity/Name`
   - `Package/Identity/Publisher` (for example `CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`)
3. Rebuild the Store MSIX with your exact Partner Center identity:
   ```powershell
   $env:KAI_MSIX_NAME = "YourPartnerCenterPackageName"
   $env:KAI_MSIX_PUBLISHER = "CN=YOUR-PARTNER-CENTER-ID"
   powershell -ExecutionPolicy Bypass -File tools\Build-MSIX.ps1 -Version "1.2.0.0"
   ```
4. Upload `release\KAI-Desktop-Windows-x64.msix` in **Packages** inside your Partner Center submission.
   - Note: `AppxManifest.xml` requests `<rescap:Capability Name="runFullTrust" />`, `<Capability Name="internetClient" />`, and `<DeviceCapability Name="microphone" />`. In the Partner Center submission form, briefly explain that KAI is a desktop AI assistant requiring `runFullTrust` to run its local Python assistant server and `microphone` for user-initiated voice commands.
5. Submit for certification!
