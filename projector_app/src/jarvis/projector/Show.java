package jarvis.projector;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * Jarvis's own screen on the projector: one full-screen page that keeps the projector awake.
 *
 * The pages are not inside the app. Jarvis leaves them in the app's folder on the projector
 * (/sdcard/Android/data/jarvis.projector/files, see projector.py) and the app serves them to its own web view
 * as https://jarvis.projector/<name>, so a page is written once for the PC's browser and works here unchanged:
 * "/night" finds night.html, "/night-data" finds night-data.json. Nothing here needs the PC to be awake.
 *
 * A page Jarvis has not left there is looked for inside the app itself (projector_app/assets), which is where the
 * home screen lives (Home.java): it has to be there after a factory-fresh start with the PC off.
 *
 * Which page: the "page" extra of the intent that starts it ("night" when there is none, as from the remote).
 * What a page logs shows in the projector's log under "JarvisPage".
 */
public class Show extends Activity {
    static final String HOST = "jarvis.projector";
    static final String[] ENDINGS = {"", ".html", ".json"};
    WebView web;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        web = new WebView(this);
        web.setBackgroundColor(Color.BLACK);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri address = request.getUrl();
                return HOST.equals(address.getHost()) ? file(address.getPath()) : null;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onConsoleMessage(ConsoleMessage said) {
                Log.i("JarvisPage", said.message() + " (" + said.sourceId() + ":" + said.lineNumber() + ")");
                return true;
            }
        });
        setContentView(web);
        ready();
        open(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        open(intent);
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    @Override protected void onResume() { super.onResume(); web.onResume(); }
    @Override protected void onPause() { web.onPause(); super.onPause(); }
    @Override protected void onDestroy() { web.destroy(); super.onDestroy(); }

    /** Before the first page loads: what a screen built on this one adds to the web view. */
    void ready() { }

    void open(Intent intent) {
        String page = intent.getStringExtra("page");
        web.loadUrl("https://" + HOST + "/" + (page == null || page.isEmpty() ? "night" : page));
    }

    /** The file Jarvis left for this path, or "not found". Only files inside the app's own folder. */
    WebResourceResponse file(String path) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        File folder = getExternalFilesDir(null);
        String name = path == null ? "" : path.replaceAll("^/+", "");
        try {
            String inside = folder.getCanonicalPath() + File.separator;
            for (String ending : ENDINGS) {
                File found = new File(folder, name + ending);
                if (found.isFile() && found.getCanonicalPath().startsWith(inside)) {
                    String kind = kind(found.getName());
                    return new WebResourceResponse(kind, kind.startsWith("image/") ? null : "utf-8", 200, "OK",
                            headers, new FileInputStream(found));
                }
            }
        } catch (IOException | NullPointerException error) {
            Log.w("JarvisPage", "could not read " + path + ": " + error);
        }
        if (name.matches("[\\w.-]+")) {
            for (String ending : ENDINGS) {
                try {
                    InputStream inside = getAssets().open(name + ending);
                    String kind = kind(name + ending);
                    return new WebResourceResponse(kind, kind.startsWith("image/") ? null : "utf-8", 200, "OK",
                            headers, inside);
                } catch (IOException missing) {
                    // not that one
                }
            }
        }
        return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers,
                new ByteArrayInputStream(new byte[0]));
    }

    static String kind(String name) {
        String ending = name.substring(name.lastIndexOf('.') + 1).toLowerCase();
        switch (ending) {
            case "html": return "text/html";
            case "css": return "text/css";
            case "js": return "text/javascript";
            case "json": return "application/json";
            case "svg": return "image/svg+xml";
            case "png": return "image/png";
            case "jpg": case "jpeg": return "image/jpeg";
            default: return "text/plain";
        }
    }
}
