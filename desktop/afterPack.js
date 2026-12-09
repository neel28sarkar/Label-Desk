// Windows: give "Label Desk.exe" its own icon and name (instead of Electron's), without needing Wine on the build machine.
const path = require('path');
const fs = require('fs');

exports.default = async function afterPack(ctx) {
  if (ctx.electronPlatformName !== 'win32') return;
  const ResEdit = await require('resedit/cjs').load();
  const PE = await import('pe-library');
  const exePath = path.join(ctx.appOutDir, ctx.packager.appInfo.productFilename + '.exe');
  const exe = PE.NtExecutable.from(fs.readFileSync(exePath), { ignoreCert: true });
  const res = PE.NtExecutableResource.from(exe);
  const ico = ResEdit.Data.IconFile.from(fs.readFileSync(path.join(__dirname, 'build', 'icon.ico')));
  const group = ResEdit.Resource.IconGroupEntry.fromEntries(res.entries)[0];
  ResEdit.Resource.IconGroupEntry.replaceIconsForResource(res.entries, group.id, group.lang, ico.icons.map(i => i.data));
  const vi = ResEdit.Resource.VersionInfo.fromEntries(res.entries)[0];
  const [a, b, c] = ctx.packager.appInfo.version.split('.').map(Number);
  vi.setFileVersion(a, b, c, 0); vi.setProductVersion(a, b, c, 0);
  for (const lang of vi.getAllLanguagesForStringValues()) {
    vi.setStringValues(lang, {
      ProductName: 'Label Desk', FileDescription: 'Label Desk', CompanyName: 'Label Desk contributors',
      InternalName: 'Label Desk', OriginalFilename: 'Label Desk.exe', LegalCopyright: 'Copyright 2026 Label Desk contributors. Apache License 2.0',
      FileVersion: `${a}.${b}.${c}`, ProductVersion: `${a}.${b}.${c}`
    });
  }
  vi.outputToResourceEntries(res.entries);
  res.outputResource(exe);
  fs.writeFileSync(exePath, Buffer.from(exe.generate()));
  console.log(`  • Label Desk icon and name set on ${path.basename(exePath)} (${ctx.arch === 1 ? 'x64' : ctx.arch === 0 ? 'ia32' : ctx.arch === 3 ? 'arm64' : 'arch ' + ctx.arch})`);
};
