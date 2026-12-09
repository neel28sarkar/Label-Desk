// Builds the universal (Apple Silicon + Intel) Mac app on any OS from stage/ (python3 stage.py first).
// Signing happens on the Mac itself (ad-hoc).
const { packager } = require('@electron/packager');
const path = require('path');
(async () => {
  const common = {
    dir: path.join(__dirname, 'stage'), name: 'Label Desk', executableName: 'Label Desk', platform: 'darwin', electronVersion: '43.8.3',
    out: path.join(__dirname, 'dist-mac'), overwrite: true, asar: { unpack: '**/*.node' }, prune: false, icon: path.join(__dirname, 'build', 'icon.icns'),
    ignore: [/\/prebuilds\/win32-/],                    // the Bluetooth library's Windows parts
    appBundleId: 'io.github.neel28sarkar.labeldesk', appCategoryType: 'public.app-category.business',
    appCopyright: 'Copyright 2026 Label Desk contributors. Apache License 2.0', appVersion: require('./package.json').version, buildVersion: require('./package.json').version, darwinDarkModeSupport: true,
    extendInfo: {
      NSBluetoothAlwaysUsageDescription: 'Label Desk uses Bluetooth to print to your label printer.',
      NSBluetoothPeripheralUsageDescription: 'Label Desk uses Bluetooth to print to your label printer.',
      NSLocalNetworkUsageDescription: 'Label Desk finds your other computers running Label Desk on this network to keep the address book in step.',
      LSApplicationCategoryType: 'public.app-category.business',
      CFBundleDocumentTypes: [
        { CFBundleTypeName: 'PDF document', CFBundleTypeRole: 'Viewer', LSHandlerRank: 'Alternate', LSItemContentTypes: ['com.adobe.pdf'] },
        { CFBundleTypeName: 'Image', CFBundleTypeRole: 'Viewer', LSHandlerRank: 'Alternate', LSItemContentTypes: ['public.png', 'public.jpeg'] }
      ]
    }
  };
  // Electron fuses: the app can't be turned into a plain Node.js runtime, can't be opened with a debugger or given
  // Node options from outside, and runs only its own packaged code.
  const { flipFuses, FuseVersion, FuseV1Options } = require('@electron/fuses');
  const fuse = appDir => flipFuses(path.join(appDir, 'Label Desk.app'), { version: FuseVersion.V1, resetAdHocDarwinSignature: false,
    [FuseV1Options.RunAsNode]: false, [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
    [FuseV1Options.EnableNodeCliInspectArguments]: false, [FuseV1Options.OnlyLoadAppFromAsar]: true, [FuseV1Options.GrantFileProtocolExtraPrivileges]: false });
  const [x64] = await packager({ ...common, arch: 'x64' });
  const [arm64] = await packager({ ...common, arch: 'arm64' });
  await fuse(x64); await fuse(arm64);
  // Join the two into one app that runs natively on both. The merge library refuses to run off a Mac only
  // because Apple's lipo is missing there; tools/lipo stands in for it.
  const { makeUniversalApp } = require('@electron/universal');
  const real = process.platform; Object.defineProperty(process, 'platform', { value: 'darwin' });
  const outAppPath = path.resolve(__dirname, 'dist-mac', 'Label Desk-darwin-universal', 'Label Desk.app');
  try {
    await makeUniversalApp({ x64AppPath: path.resolve(x64, 'Label Desk.app'), arm64AppPath: path.resolve(arm64, 'Label Desk.app'), outAppPath, force: true,
      x64ArchFiles: '**/*.node' });        // the Bluetooth library is already one file for both kinds of Mac
  } finally { Object.defineProperty(process, 'platform', { value: real }); }
  console.log('built', outAppPath);
})().catch(e => { console.error(e); process.exit(1); });
