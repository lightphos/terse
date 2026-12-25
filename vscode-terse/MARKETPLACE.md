# Publishing `vscode-terse` to the Visual Studio Marketplace

Steps to publish the extension so it can be installed into main VS Code.

1. Confirm or create the Marketplace publisher matching `publisher` in
   `package.json` (currently `lightphos`):

   ```bash
   npx vsce create-publisher lightphos
   ```

   Follow prompts — you'll need to provide a Microsoft account and verify.
   If you use a different publisher ID, update `package.json` before packaging.

2. Create a Personal Access Token (PAT) for publishing (follow vsce docs). Then export it:

   ```bash
   export VSCE_PAT=your_personal_access_token
   # On PowerShell
   $env:VSCE_PAT = 'your_personal_access_token'
   ```

3. From the extension folder, increment the `version` in `package.json` and publish:

   ```bash
   npm run package      # creates .vsix locally
   npm run publish      # runs `vsce publish` (requires VSCE_PAT)
   ```

4. After publishing, your extension will appear in the Marketplace under your publisher.

Notes:
- `images/icon.png` is currently a 1x1 placeholder. Replace it with a designed
  128x128 PNG before Marketplace publishing.
- See https://code.visualstudio.com/api/working-with-extensions/publishing-extension for more details.

Note: this repository now contains a `LICENSE` file (MIT). Packaging via `vsce package` will no longer prompt about a missing license.
