package io.github.neel28sarkar.labeldesk;

// Label Desk for Android. Shows the same Label Desk page as the web app (bundled inside the app, works offline)
// and does the Bluetooth part itself, because Android's WebView has no Web Bluetooth. The page talks to this
// code through native-bridge.js. The printer chosen once is remembered and reconnected without asking.

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCallback;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattDescriptor;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.ClipData;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Parcelable;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.util.Log;
import android.view.View;
import android.view.Window;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.ListView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

public class MainActivity extends Activity {
    static final String TAG = "LabelDesk";
    static final String HOST = "label.desk";
    static final String START = "https://" + HOST + "/index.html";
    static final UUID CCCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb");
    static final int REQ_FILES = 11, REQ_PERMS = 12, REQ_BT_ON = 13, REQ_SAVE = 14;
    int saveId = 0; byte[] saveBytes;      // a file the page is saving (waiting for the "save as" screen)
    static final String SCAN = "android.permission.BLUETOOTH_SCAN", CONNECT = "android.permission.BLUETOOTH_CONNECT";

    final Handler main = new Handler(Looper.getMainLooper());
    WebView web;
    BluetoothAdapter adapter;
    SharedPreferences prefs;
    ValueCallback<Uri[]> fileCallback;
    boolean pageReady = false;
    final List<String> pendingFiles = new ArrayList<>();
    final Map<String, Link> links = new HashMap<>();
    Runnable afterPermission;

    // ------------------------------------------------------------------ window
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("labeldesk", MODE_PRIVATE);
        BluetoothManager bm = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
        adapter = bm == null ? null : bm.getAdapter();
        Window w = getWindow();
        w.setStatusBarColor(Color.rgb(0xec, 0xee, 0xf2));
        w.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);

        web = new WebView(this);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setTextZoom(100);
        s.setSupportZoom(false);
        web.addJavascriptInterface(new Bridge(), "LDBle");
        web.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) { return asset(r.getUrl()); }
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {   // Android 7+ routes the newer variant here too
                Uri u = Uri.parse(url);
                if (HOST.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { /* nothing to open it */ }
                return true;
            }
            @Override public void onPageFinished(WebView v, String url) { pageReady = true; flushFiles(); flushAuth(); }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) { return chooseFiles(cb, p); }
            @Override public boolean onConsoleMessage(ConsoleMessage m) { Log.d(TAG, m.message()); return true; }
        });
        web.loadUrl(START);
        if (!authReturn(getIntent())) takeShared(getIntent());
        askPermissions(new Runnable() { public void run() { preconnect(); } });
    }
    // Start connecting to the printer used last time straight away, while the page is still loading;
    // the page picks up this connection when it asks for the printer.
    void preconnect() {
        String mac = prefs.getString("mac", null);
        if (mac == null || adapter == null || !adapter.isEnabled() || !hasPermissions() || links.containsKey(mac)) return;
        try { Link l = new Link(adapter.getRemoteDevice(mac)); links.put(mac, l); l.connect(0); }
        catch (Exception e) { Log.w(TAG, "preconnect failed", e); }
    }
    // Back leaves Label Desk running (and connected to the printer) instead of closing it.
    @Override public void onBackPressed() { moveTaskToBack(true); }
    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); setIntent(i); if (!authReturn(i)) takeShared(i); }
    @Override protected void onPause() { super.onPause(); web.onPause(); }
    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onDestroy() {
        for (Link l : new ArrayList<>(links.values())) l.close(false);
        links.clear();
        web.destroy();
        super.onDestroy();
    }

    // The page and its files are served from inside the app at https://label.desk/ (a secure address, works offline).
    WebResourceResponse asset(Uri u) {
        if (!HOST.equals(u.getHost())) return null;
        String path = u.getPath();
        if (path == null || path.equals("/") || path.isEmpty()) path = "/index.html";
        if (path.contains("..")) return notFound();
        try {
            InputStream in = getAssets().open("web" + path);
            Map<String, String> h = new HashMap<>();
            h.put("Cache-Control", "no-cache");
            h.put("Access-Control-Allow-Origin", "https://" + HOST);
            return new WebResourceResponse(mime(path), mime(path).startsWith("text/") || path.endsWith(".js") ? "utf-8" : null, 200, "OK", h, in);
        } catch (IOException e) {
            return notFound();
        }
    }
    static WebResourceResponse notFound() {
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", new HashMap<String, String>(), new java.io.ByteArrayInputStream(new byte[0]));
    }
    static String mime(String p) {
        String l = p.toLowerCase();
        if (l.endsWith(".html")) return "text/html";
        if (l.endsWith(".js")) return "text/javascript";
        if (l.endsWith(".css")) return "text/css";
        if (l.endsWith(".png")) return "image/png";
        if (l.endsWith(".woff2")) return "font/woff2";
        if (l.endsWith(".json") || l.endsWith(".webmanifest")) return "application/json";
        if (l.endsWith(".svg")) return "image/svg+xml";
        return "application/octet-stream";
    }

    // ------------------------------------------------------------------ choosing files (PDFs, images, CSV)
    boolean chooseFiles(ValueCallback<Uri[]> cb, WebChromeClient.FileChooserParams p) {
        if (fileCallback != null) fileCallback.onReceiveValue(null);
        fileCallback = cb;
        ArrayList<String> types = new ArrayList<>();
        for (String t : p.getAcceptTypes()) for (String x : t.split(",")) { x = x.trim(); if (x.contains("/")) types.add(x); }
        Intent i = new Intent(Intent.ACTION_GET_CONTENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType(types.size() == 1 ? types.get(0) : "*/*");
        if (types.size() > 1) i.putExtra(Intent.EXTRA_MIME_TYPES, types.toArray(new String[0]));
        if (p.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try { startActivityForResult(Intent.createChooser(i, "Choose files"), REQ_FILES); }
        catch (Exception e) { fileCallback = null; cb.onReceiveValue(null); return false; }
        return true;
    }
    @Override protected void onActivityResult(int req, int res, Intent data) {
        if (req == REQ_FILES) {
            ValueCallback<Uri[]> cb = fileCallback; fileCallback = null;
            if (cb == null) return;
            ArrayList<Uri> out = new ArrayList<>();
            if (res == RESULT_OK && data != null) {
                ClipData c = data.getClipData();
                if (c != null) for (int k = 0; k < c.getItemCount(); k++) out.add(c.getItemAt(k).getUri());
                else if (data.getData() != null) out.add(data.getData());
            }
            cb.onReceiveValue(out.isEmpty() ? null : out.toArray(new Uri[0]));
            return;
        }
        if (req == REQ_SAVE) {
            int id = saveId; byte[] bytes = saveBytes; saveId = 0; saveBytes = null;
            if (id == 0) return;
            if (res != RESULT_OK || data == null || data.getData() == null) { done(id, false, null, "AbortError", "Cancelled"); return; }
            try (java.io.OutputStream o = getContentResolver().openOutputStream(data.getData())) { o.write(bytes); done(id, true, null, null, null); }
            catch (Exception e) { done(id, false, null, "NotAllowedError", "" + e.getMessage()); }
            return;
        }
        if (req == REQ_BT_ON) { runAfterPermission(); return; }
        super.onActivityResult(req, res, data);
    }

    // PDFs and images shared to Label Desk from other apps
    void takeShared(Intent i) {
        if (i == null || i.getAction() == null) return;
        ArrayList<Uri> uris = new ArrayList<>();
        String a = i.getAction();
        if (Intent.ACTION_SEND.equals(a)) { Parcelable p = i.getParcelableExtra(Intent.EXTRA_STREAM); if (p instanceof Uri) uris.add((Uri) p); }
        else if (Intent.ACTION_SEND_MULTIPLE.equals(a)) { ArrayList<Parcelable> l = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM); if (l != null) for (Parcelable p : l) if (p instanceof Uri) uris.add((Uri) p); }
        else if (Intent.ACTION_VIEW.equals(a) && i.getData() != null) uris.add(i.getData());
        if (uris.isEmpty()) return;
        i.setAction(Intent.ACTION_MAIN);
        try {
            JSONArray list = new JSONArray();
            for (Uri u : uris) {
                JSONObject f = new JSONObject();
                f.put("name", displayName(u));
                f.put("b64", Base64.encodeToString(readAll(u), Base64.NO_WRAP));
                list.put(f);
            }
            pendingFiles.add(list.toString());
            flushFiles();
        } catch (Exception e) { Log.w(TAG, "shared file failed", e); }
    }
    void flushFiles() {
        if (!pageReady) return;
        for (String l : pendingFiles) web.evaluateJavascript("window.__ldBle && window.__ldBle.openFiles(" + l + ")", null);
        pendingFiles.clear();
    }
    String displayName(Uri u) {
        String n = null;
        try (Cursor c = getContentResolver().query(u, new String[] { OpenableColumns.DISPLAY_NAME }, null, null, null)) {
            if (c != null && c.moveToFirst()) n = c.getString(0);
        } catch (Exception e) { /* fall back below */ }
        if (n == null) n = u.getLastPathSegment();
        if (n == null) n = "shared-file";
        String type = getContentResolver().getType(u);
        if (!n.contains(".") && type != null) n += type.contains("pdf") ? ".pdf" : type.contains("png") ? ".png" : type.contains("jpeg") ? ".jpg" : "";
        return n;
    }
    byte[] readAll(Uri u) throws IOException {
        try (InputStream in = getContentResolver().openInputStream(u)) {
            if (in == null) throw new IOException("can't open " + u);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[65536]; int n;
            while ((n = in.read(b)) > 0) out.write(b, 0, n);
            return out.toByteArray();
        }
    }

    // ------------------------------------------------------------------ permissions and Bluetooth on
    String[] neededPermissions() {
        return Build.VERSION.SDK_INT >= 31 ? new String[] { SCAN, CONNECT } : new String[] { Manifest.permission.ACCESS_FINE_LOCATION };
    }
    boolean hasPermissions() {
        for (String p : neededPermissions()) if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) return false;
        return true;
    }
    void askPermissions(Runnable then) {
        afterPermission = then;
        if (hasPermissions()) { runAfterPermission(); return; }
        requestPermissions(neededPermissions(), REQ_PERMS);
    }
    @Override public void onRequestPermissionsResult(int req, String[] perms, int[] res) {
        if (req == REQ_PERMS) runAfterPermission();
    }
    void runAfterPermission() { Runnable r = afterPermission; afterPermission = null; if (r != null) r.run(); }
    // Runs `ok` once Bluetooth is allowed and switched on; otherwise reports why not.
    void whenReady(final Runnable ok, final Fail fail) {
        if (adapter == null) { fail.fail("NotSupportedError", "This phone has no Bluetooth"); return; }
        if (!hasPermissions()) {
            askPermissions(new Runnable() { public void run() {
                if (hasPermissions()) whenReady(ok, fail);
                else fail.fail("SecurityError", "Allow Label Desk to find and connect to nearby devices (Settings › Apps › Label Desk › Permissions)");
            } });
            return;
        }
        if (!adapter.isEnabled()) {
            afterPermission = new Runnable() { public void run() {
                if (adapter.isEnabled()) ok.run(); else fail.fail("NetworkError", "Bluetooth is switched off");
            } };
            try { startActivityForResult(new Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE), REQ_BT_ON); }
            catch (Exception e) { afterPermission = null; fail.fail("NetworkError", "Bluetooth is switched off"); }
            return;
        }
        ok.run();
    }
    interface Fail { void fail(String name, String message); }

    // ------------------------------------------------------------------ answering the page
    void done(int id, boolean ok, String payloadJson, String errName, String errMsg) {
        final String js = "window.__ldBle && window.__ldBle.done(" + id + "," + ok + "," + (payloadJson == null ? "null" : payloadJson) + ","
            + JSONObject.quote(errName == null ? "" : errName) + "," + JSONObject.quote(errMsg == null ? "" : errMsg) + ")";
        main.post(new Runnable() { public void run() { web.evaluateJavascript(js, null); } });
    }
    void js(final String s) { main.post(new Runnable() { public void run() { web.evaluateJavascript(s, null); } }); }
    Fail failer(final int id) { return new Fail() { public void fail(String n, String m) { done(id, false, null, n, m); } }; }
    static String q(String s) { return JSONObject.quote(s == null ? "" : s); }

    // ---- Microsoft 365 sign-in: Microsoft's page opens in the browser and comes back to this app
    // (io.github.neel28sarkar.labeldesk://auth). The long-lived sign-in is kept in this app's private storage and
    // never given to the page; the page gets only short-lived access tokens.
    static final String LOGIN = "https://login.microsoftonline.com/";
    String pendingAuth = null;
    boolean authReturn(Intent i) {
        Uri u = i == null ? null : i.getData();
        if (u == null || !"io.github.neel28sarkar.labeldesk".equals(u.getScheme()) || !"auth".equals(u.getHost())) return false;
        pendingAuth = u.toString(); flushAuth(); return true;
    }
    void flushAuth() {
        if (pendingAuth == null || !pageReady) return;
        js("window.__ldAuthReturn && window.__ldAuthReturn(" + q(pendingAuth) + ")"); pendingAuth = null;
    }
    void tokenPost(final int id, final String tenant, final String body) {
        new Thread(new Runnable() { public void run() {
            try {
                if (!tenant.matches("[A-Za-z0-9.-]{1,100}")) throw new IOException("bad directory name");
                java.net.HttpURLConnection c = (java.net.HttpURLConnection) new java.net.URL(LOGIN + tenant + "/oauth2/v2.0/token").openConnection();
                c.setRequestMethod("POST"); c.setDoOutput(true); c.setConnectTimeout(20000); c.setReadTimeout(30000);
                c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                c.getOutputStream().write(body.getBytes("UTF-8"));
                int code = c.getResponseCode();
                InputStream in = code < 400 ? c.getInputStream() : c.getErrorStream();
                ByteArrayOutputStream b = new ByteArrayOutputStream(); byte[] buf = new byte[8192]; int n;
                while (in != null && (n = in.read(buf)) > 0) b.write(buf, 0, n);
                JSONObject j = new JSONObject(b.size() > 0 ? b.toString("UTF-8") : "{}");
                if (code >= 400) {
                    if ("invalid_grant".equals(j.optString("error"))) prefs.edit().remove("m365rt").apply();
                    String m = j.optString("error_description", j.optString("error", "sign-in refused"));
                    done(id, false, null, "NetworkError", m.split("\r\n")[0]); return;
                }
                if (j.has("refresh_token")) { prefs.edit().putString("m365rt", j.getString("refresh_token")).apply(); j.remove("refresh_token"); }
                done(id, true, j.toString(), null, null);
            } catch (Exception e) { done(id, false, null, "NetworkError", String.valueOf(e.getMessage())); }
        } }).start();
    }

    // ------------------------------------------------------------------ choosing the printer (first time only)
    void choose(final int id) {
        final BluetoothLeScanner scanner = adapter.getBluetoothLeScanner();
        if (scanner == null) { done(id, false, null, "NetworkError", "Bluetooth is switched off"); return; }
        final ArrayList<BluetoothDevice> found = new ArrayList<>();
        final ArrayAdapter<String> names = new ArrayAdapter<>(this, android.R.layout.simple_list_item_1);
        final boolean[] answered = { false };
        final String last = prefs.getString("mac", null);
        final ScanCallback cb = new ScanCallback() {
            @Override public void onScanResult(int type, final ScanResult r) {
                main.post(new Runnable() { public void run() {
                    BluetoothDevice d = r.getDevice();
                    for (BluetoothDevice x : found) if (x.getAddress().equals(d.getAddress())) return;
                    String n = d.getName();
                    if (n == null && r.getScanRecord() != null) n = r.getScanRecord().getDeviceName();
                    if (n == null || n.trim().isEmpty()) return;                      // unnamed devices are never the printer
                    String label = n + (d.getAddress().equals(last) ? "   (used last time)" : "");
                    if (looksLikePrinter(n) || d.getAddress().equals(last)) { found.add(0, d); names.insert(label, 0); }
                    else { found.add(d); names.add(label); }
                } });
            }
        };
        TextView hint = new TextView(this);
        hint.setPadding(48, 24, 48, 16);
        hint.setText("Switch the printer on and close Label Expert on other phones. Searching…"
            + (Build.VERSION.SDK_INT < 31 ? "\nOn this Android version, Location must be switched on to find Bluetooth devices." : ""));
        final ListView list = new ListView(this);
        list.addHeaderView(hint, null, false);
        list.setAdapter(names);
        final AlertDialog dlg = new AlertDialog.Builder(this)
            .setTitle("Choose your printer")
            .setView(list)
            .setNegativeButton("Cancel", null)
            .create();
        list.setOnItemClickListener(new AdapterView.OnItemClickListener() {
            public void onItemClick(AdapterView<?> parent, View view, int position, long rowId) {
                int which = position - list.getHeaderViewsCount();
                if (which < 0 || which >= found.size() || answered[0]) return;
                answered[0] = true;
                try { scanner.stopScan(cb); } catch (Exception e) { /* already stopped */ }
                BluetoothDevice d = found.get(which);
                String n = d.getName() == null ? "" : d.getName();
                prefs.edit().putString("mac", d.getAddress()).putString("name", n).apply();
                done(id, true, "{\"id\":" + q(d.getAddress()) + ",\"name\":" + q(n) + "}", null, null);
                dlg.dismiss();
            }
        });
        dlg.setOnDismissListener(new DialogInterface.OnDismissListener() { public void onDismiss(DialogInterface di) {
            try { scanner.stopScan(cb); } catch (Exception e) { /* already stopped */ }
            if (!answered[0]) { answered[0] = true; done(id, false, null, "NotFoundError", "User cancelled the requestDevice() chooser."); }
        } });
        dlg.show();
        ScanSettings set = new ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build();
        try { scanner.startScan(null, set, cb); }
        catch (Exception e) { answered[0] = true; dlg.dismiss(); done(id, false, null, "SecurityError", "Bluetooth search isn't allowed: " + e.getMessage()); }
    }
    static boolean looksLikePrinter(String n) {
        String l = n.toLowerCase();
        return l.contains("print") || l.contains("label") || l.contains("helett") || l.contains("rapid") || l.contains("neo") || l.matches("^[a-z]{1,4}[- ]?\\d.*");
    }

    // ------------------------------------------------------------------ one printer connection
    class Link extends BluetoothGattCallback {
        final String mac; final BluetoothDevice dev;
        BluetoothGatt gatt; int connectId; int maxWrite = 20;
        boolean open = false, retried = false, discovering = false, connecting = false, ready = false;
        String readyPayload;
        final LinkedList<Op> queue = new LinkedList<>(); Op active;
        Runnable connectTimeout;
        Link(BluetoothDevice d) { dev = d; mac = d.getAddress(); }

        void connect(int id) {
            connectId = id; connecting = true;
            gatt = dev.connectGatt(MainActivity.this, false, this, BluetoothDevice.TRANSPORT_LE);
            connectTimeout = new Runnable() { public void run() { failConnect("NetworkError", "The printer didn't answer"); } };
            main.postDelayed(connectTimeout, 15000);
        }
        void failConnect(String n, String m) {
            if (!connecting) return;
            connecting = false; int id = connectId; connectId = 0; main.removeCallbacks(connectTimeout);
            close(false); if (id != 0) done(id, false, null, n, m);
        }
        @Override public void onConnectionStateChange(final BluetoothGatt g, final int status, final int state) {
            main.post(new Runnable() { public void run() {
                if (g != gatt) { g.close(); return; }
                if (state == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                    open = true;
                    g.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH);      // shorter gaps: quicker setup and sending
                    // ask for big packets first (up to 512 bytes per write), then look at the services
                    if (!g.requestMtu(517)) discover(g);
                    else main.postDelayed(new Runnable() { public void run() { if (connecting) discover(g); } }, 1000);
                    return;
                }
                if (connecting) {
                    // Android often fails the first attempt with status 133: try once more
                    if (!retried && status != BluetoothGatt.GATT_SUCCESS) {
                        retried = true; try { g.close(); } catch (Exception e) { /* ignore */ }
                        main.postDelayed(new Runnable() { public void run() {
                            if (connecting) gatt = dev.connectGatt(MainActivity.this, false, Link.this, BluetoothDevice.TRANSPORT_LE);
                        } }, 600);
                        return;
                    }
                    failConnect("NetworkError", "Couldn't connect (Bluetooth status " + status + ")");
                    return;
                }
                close(true);
            } });
        }
        @Override public void onMtuChanged(final BluetoothGatt g, final int mtu, final int status) {
            main.post(new Runnable() { public void run() {
                if (status == BluetoothGatt.GATT_SUCCESS && mtu > 23) maxWrite = Math.min(512, mtu - 3);
                if (connecting) discover(g);
            } });
        }
        boolean discovered = false;
        void discover(BluetoothGatt g) { if (discovering || g != gatt) return; discovering = true; if (!g.discoverServices()) failConnect("NetworkError", "Couldn't read the printer's services"); }
        @Override public void onServicesDiscovered(final BluetoothGatt g, final int status) {
            main.post(new Runnable() { public void run() {
                if (!connecting || discovered) return;
                if (status != BluetoothGatt.GATT_SUCCESS) { failConnect("NetworkError", "Couldn't read the printer's services"); return; }
                discovered = true;
                try {
                    JSONArray svcs = new JSONArray();
                    for (BluetoothGattService s : g.getServices()) {
                        JSONArray chars = new JSONArray();
                        for (BluetoothGattCharacteristic c : s.getCharacteristics()) {
                            JSONObject o = new JSONObject(); o.put("uuid", c.getUuid().toString()); o.put("props", c.getProperties()); chars.put(o);
                        }
                        JSONObject o = new JSONObject(); o.put("uuid", s.getUuid().toString()); o.put("chars", chars); svcs.put(o);
                    }
                    JSONObject r = new JSONObject(); r.put("services", svcs); r.put("maxWrite", maxWrite);
                    readyPayload = r.toString(); ready = true; connecting = false;
                    int id = connectId; connectId = 0; main.removeCallbacks(connectTimeout);
                    if (id != 0) done(id, true, readyPayload, null, null);
                } catch (Exception e) { failConnect("NetworkError", "Couldn't read the printer's services: " + e.getMessage()); }
            } });
        }
        BluetoothGattCharacteristic find(String svc, String chr) {
            if (gatt == null) return null;
            BluetoothGattService s = gatt.getService(UUID.fromString(svc));
            return s == null ? null : s.getCharacteristic(UUID.fromString(chr));
        }

        // Android runs one Bluetooth operation at a time: queue them, each finishing on its callback.
        abstract class Op { int id; abstract boolean start(); Runnable timeout; }
        void enqueue(Op op) { queue.add(op); next(); }
        void next() {
            while (active == null && !queue.isEmpty()) {
                final Op op = queue.removeFirst();
                if (!open || gatt == null) { done(op.id, false, null, "NetworkError", "GATT Server is disconnected."); continue; }
                active = op;
                boolean started;
                try { started = op.start(); } catch (Exception e) { started = false; }
                if (!started) { active = null; done(op.id, false, null, "NetworkError", "The printer refused the write"); continue; }
                op.timeout = new Runnable() { public void run() { if (active == op) { active = null; done(op.id, false, null, "NetworkError", "The printer stopped answering"); next(); } } };
                main.postDelayed(op.timeout, 6000);
            }
        }
        void finish(boolean ok, String payload, String err) {
            Op op = active; if (op == null) return;
            active = null; main.removeCallbacks(op.timeout);
            done(op.id, ok, payload, ok ? null : "NetworkError", err);
            next();
        }
        @Override public void onCharacteristicWrite(BluetoothGatt g, BluetoothGattCharacteristic c, final int status) {
            main.post(new Runnable() { public void run() { finish(status == BluetoothGatt.GATT_SUCCESS, null, "Write failed (status " + status + ")"); } });
        }
        @Override public void onDescriptorWrite(BluetoothGatt g, BluetoothGattDescriptor d, final int status) {
            main.post(new Runnable() { public void run() { finish(status == BluetoothGatt.GATT_SUCCESS, null, "Couldn't switch on printer replies (status " + status + ")"); } });
        }
        @Override public void onCharacteristicRead(BluetoothGatt g, BluetoothGattCharacteristic c, final int status) {
            final byte[] v = c.getValue();
            main.post(new Runnable() { public void run() {
                finish(status == BluetoothGatt.GATT_SUCCESS, q(Base64.encodeToString(v == null ? new byte[0] : v, Base64.NO_WRAP)), "Read failed (status " + status + ")");
            } });
        }
        @Override public void onCharacteristicChanged(BluetoothGatt g, BluetoothGattCharacteristic c) {
            byte[] v = c.getValue();
            js("window.__ldBle && window.__ldBle.changed(" + q(mac) + "," + q(c.getService().getUuid().toString()) + "," + q(c.getUuid().toString()) + ","
               + q(Base64.encodeToString(v == null ? new byte[0] : v, Base64.NO_WRAP)) + ")");
        }

        void write(int id, String svc, String chr, String b64, final boolean withResponse) {
            final BluetoothGattCharacteristic c = find(svc, chr);
            if (c == null) { done(id, false, null, "NotFoundError", "No such characteristic"); return; }
            final byte[] v = Base64.decode(b64, Base64.DEFAULT);
            if (v.length > maxWrite) { done(id, false, null, "NotSupportedError", "Value too long for this connection"); return; }
            Op op = new Op() { boolean start() {
                c.setWriteType(withResponse ? BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT : BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE);
                c.setValue(v);
                return gatt.writeCharacteristic(c);
            } };
            op.id = id; enqueue(op);
        }
        void notify(int id, String svc, String chr, final boolean on) {
            final BluetoothGattCharacteristic c = find(svc, chr);
            if (c == null) { done(id, false, null, "NotFoundError", "No such characteristic"); return; }
            final BluetoothGattDescriptor d = c.getDescriptor(CCCD);
            if (!gatt.setCharacteristicNotification(c, on)) { done(id, false, null, "NetworkError", "Couldn't switch on printer replies"); return; }
            if (d == null) { done(id, true, null, null, null); return; }
            Op op = new Op() { boolean start() {
                boolean indicate = (c.getProperties() & BluetoothGattCharacteristic.PROPERTY_NOTIFY) == 0;
                d.setValue(!on ? BluetoothGattDescriptor.DISABLE_NOTIFICATION_VALUE
                    : indicate ? BluetoothGattDescriptor.ENABLE_INDICATION_VALUE : BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE);
                return gatt.writeDescriptor(d);
            } };
            op.id = id; enqueue(op);
        }
        void read(int id, String svc, String chr) {
            final BluetoothGattCharacteristic c = find(svc, chr);
            if (c == null) { done(id, false, null, "NotFoundError", "No such characteristic"); return; }
            Op op = new Op() { boolean start() { return gatt.readCharacteristic(c); } };
            op.id = id; enqueue(op);
        }
        void close(boolean tellPage) {
            boolean wasOpen = open; open = false;
            if (active != null) { main.removeCallbacks(active.timeout); done(active.id, false, null, "NetworkError", "GATT Server is disconnected."); active = null; }
            for (Op op : queue) done(op.id, false, null, "NetworkError", "GATT Server is disconnected.");
            queue.clear();
            if (gatt != null) { try { gatt.disconnect(); } catch (Exception e) { /* ignore */ } try { gatt.close(); } catch (Exception e) { /* ignore */ } gatt = null; }
            if (links.get(mac) == this) links.remove(mac);
            if (tellPage || wasOpen) js("window.__ldBle && window.__ldBle.disconnected(" + q(mac) + ")");
        }
    }

    // ------------------------------------------------------------------ calls from the page (native-bridge.js)
    class Bridge {
        @JavascriptInterface public void m365Open(String url) {
            if (url == null || !url.startsWith(LOGIN) || !url.contains("/oauth2/v2.0/authorize?")) return;
            final Uri u = Uri.parse(url);
            main.post(new Runnable() { public void run() { try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { /* no browser */ } } });
        }
        @JavascriptInterface public void m365Token(int id, String tenant, String body) {
            if (body == null || !body.contains("grant_type=authorization_code")) { done(id, false, null, "SecurityError", "not allowed"); return; }
            tokenPost(id, tenant, body);
        }
        @JavascriptInterface public void m365Refresh(int id, String tenant, String clientId, String scope) {
            String rt = prefs.getString("m365rt", null);
            if (rt == null) { done(id, false, null, "NotAllowedError", "signed out"); return; }
            try {
                tokenPost(id, tenant, "client_id=" + java.net.URLEncoder.encode(clientId, "UTF-8") + "&grant_type=refresh_token&refresh_token="
                    + java.net.URLEncoder.encode(rt, "UTF-8") + "&scope=" + java.net.URLEncoder.encode(scope, "UTF-8"));
            } catch (Exception e) { done(id, false, null, "NetworkError", String.valueOf(e.getMessage())); }
        }
        @JavascriptInterface public void m365SignOut() { prefs.edit().remove("m365rt").apply(); }
        @JavascriptInterface public String remembered() {
            String mac = prefs.getString("mac", null);
            return mac == null ? "" : "{\"id\":" + q(mac) + ",\"name\":" + q(prefs.getString("name", "")) + "}";
        }
        @JavascriptInterface public void choose(final int id) {
            main.post(new Runnable() { public void run() { whenReady(new Runnable() { public void run() { MainActivity.this.choose(id); } }, failer(id)); } });
        }
        @JavascriptInterface public void connect(final int id, final String mac) {
            main.post(new Runnable() { public void run() { whenReady(new Runnable() { public void run() {
                Link old = links.get(mac);
                if (old != null && old.open && old.ready) { done(id, true, old.readyPayload, null, null); return; }   // connected at launch
                if (old != null && old.connecting) { old.connectId = id; return; }                             // still connecting: answer when ready
                if (old != null) old.close(false);
                BluetoothDevice d;
                try { d = adapter.getRemoteDevice(mac); } catch (Exception e) { done(id, false, null, "NotFoundError", "Unknown printer"); return; }
                Link l = new Link(d); links.put(mac, l); l.connect(id);
            } }, failer(id)); } });
        }
        @JavascriptInterface public void write(final int id, final String mac, final String svc, final String chr, final String b64, final boolean withResponse) {
            main.post(new Runnable() { public void run() {
                Link l = links.get(mac);
                if (l == null || !l.open) done(id, false, null, "NetworkError", "GATT Server is disconnected."); else l.write(id, svc, chr, b64, withResponse);
            } });
        }
        @JavascriptInterface public void notify(final int id, final String mac, final String svc, final String chr, final boolean on) {
            main.post(new Runnable() { public void run() {
                Link l = links.get(mac);
                if (l == null || !l.open) done(id, false, null, "NetworkError", "GATT Server is disconnected."); else l.notify(id, svc, chr, on);
            } });
        }
        @JavascriptInterface public void read(final int id, final String mac, final String svc, final String chr) {
            main.post(new Runnable() { public void run() {
                Link l = links.get(mac);
                if (l == null || !l.open) done(id, false, null, "NetworkError", "GATT Server is disconnected."); else l.read(id, svc, chr);
            } });
        }
        // Save a file the page made (Excel template, address book export): Android asks where to put it
        @JavascriptInterface public void saveFile(final int id, final String name, final String mime, final String b64) {
            main.post(new Runnable() { public void run() {
                if (saveId != 0) done(saveId, false, null, "AbortError", "Cancelled");
                saveId = id; saveBytes = Base64.decode(b64, Base64.DEFAULT);
                Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT); i.addCategory(Intent.CATEGORY_OPENABLE); i.setType(mime); i.putExtra(Intent.EXTRA_TITLE, name);
                try { startActivityForResult(i, REQ_SAVE); } catch (Exception e) { saveId = 0; saveBytes = null; done(id, false, null, "NotSupportedError", "No app to save files"); }
            } });
        }
        @JavascriptInterface public void disconnect(final String mac) {
            main.post(new Runnable() { public void run() { Link l = links.get(mac); if (l != null) l.close(false); } });
        }
    }
}
