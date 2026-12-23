package de.liedfilter.regie;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.WindowManager;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Schlanke Huelle um die Handy-App des Regie-Plugins: Die Seiten kommen immer vom Rechner
 * (http://ADRESSE/app), werden also mit dem Plugin aktuell. Die App selbst merkt sich nur die Adresse,
 * haelt den Bildschirm an und zeigt alles ohne Browserleiste.
 *
 * Demo (Nutzer, 23.12.2026): Die App-Seite schickt mit Verbindung ihre eigene Seite und die Ablauf-Seite
 * (demoMerken). Im Demo liefert die Huelle genau diese unter derselben Adresse aus (gleicher localStorage, dort
 * liegt der letzte Stand) und laesst nichts ans Netz.
 */
public class MainActivity extends Activity {
    private static final String START = "file:///android_asset/start.html";
    private WebView web;
    private SharedPreferences prefs;
    private volatile boolean demo = false;
    // Nie stumm schwarz: haengt eine Seite vom Rechner laenger, zurueck zur Startseite (die versucht es weiter)
    private final Handler uhr = new Handler(Looper.getMainLooper());
    private int fortschritt = 100;
    private final Runnable waechter = () -> {
        if (fortschritt < 100 && !demo) web.loadUrl(START + "#fehler=" + Uri.encode(prefs.getString("adresse", "")));
    };

    @Override
    protected void onCreate(Bundle zustand) {
        super.onCreate(zustand);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences("regie", MODE_PRIVATE);
        web = new WebView(this);
        web.setBackgroundColor(0xFF12161D);  // wie die App, nicht schwarz
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setUserAgentString(s.getUserAgentString() + " RegieApp/" + version());
        CookieManager.getInstance().setAcceptCookie(true);
        web.addJavascriptInterface(new Bruecke(), "RegieApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                String adr = prefs.getString("adresse", "");
                // eigene Seiten in der App, alles andere (und die APK fuers Update) im Browser
                if (u.getPath() != null && u.getPath().endsWith(".apk") || adr.isEmpty()
                        || !(u.getHost() + ":" + u.getPort()).equals(adr.contains(":") ? adr : adr + ":80")) {
                    if ("file".equals(u.getScheme())) return false;
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                    return true;
                }
                return false;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                if (!demo) return null;
                String schema = r.getUrl().getScheme();
                if (!"http".equals(schema) && !"https".equals(schema)) return null;  // file:, data:, blob:
                String p = r.getUrl().getPath() == null ? "" : r.getUrl().getPath();
                String name = p.equals("/app") || p.equals("/app/") ? "app" : p.equals("/ablauf") || p.equals("/ablauf/") ? "ablauf" : null;
                try {
                    File f = name == null ? null : demoDatei(name);
                    if (f != null && f.exists()) return new WebResourceResponse("text/html", "utf-8", new FileInputStream(f));
                } catch (Exception ignored) {
                }
                // alles andere gibt es im Demo nicht - nichts geht ans Netz
                return new WebResourceResponse("text/plain", "utf-8", 404, "Demo", new HashMap<>(),
                        new ByteArrayInputStream(new byte[0]));
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (demo) return;
                if (r.isForMainFrame())
                    v.loadUrl(START + "#fehler=" + Uri.encode(prefs.getString("adresse", "")));
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView v, int p) {
                fortschritt = p;
                if (p >= 100) uhr.removeCallbacks(waechter);
            }
        });
        web.setDownloadListener((url, ua, cd, typ, laenge) ->
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))));
        if (zustand != null) web.restoreState(zustand);
        else laden();
    }

    private File demoDatei(String name) {
        return new File(getFilesDir(), "demo-" + name + ".html");
    }

    private int version() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
        } catch (Exception e) {
            return 0;
        }
    }

    /** Erst die Startseite: sie prueft, ob das Regie-Plugin antwortet, und oeffnet dann /app. */
    private void laden() {
        web.loadUrl(START + (prefs.getString("adresse", "").isEmpty() ? "" : "#verbinden"));
    }

    private void appOeffnen() {
        fortschritt = 0;
        uhr.removeCallbacks(waechter);
        uhr.postDelayed(waechter, 10000);
        web.loadUrl("http://" + prefs.getString("adresse", "") + "/app");
    }

    /** Fuer die Startseite (Adresse) und die App-Seite (Version fuer den Update-Hinweis). */
    class Bruecke {
        @JavascriptInterface
        public int version() { return MainActivity.this.version(); }

        @JavascriptInterface
        public String adresse() { return prefs.getString("adresse", ""); }

        @JavascriptInterface
        public void setzeAdresse(String a) {
            a = a.trim().replaceFirst("^https?://", "").replaceFirst("/.*$", "");
            if (!a.isEmpty() && !a.contains(":")) a = a + ":8766";
            prefs.edit().putString("adresse", a).apply();
            runOnUiThread(MainActivity.this::laden);
        }

        @JavascriptInterface
        public void oeffnen() { runOnUiThread(MainActivity.this::appOeffnen); }

        @JavascriptInterface
        public void adresseAendern() { runOnUiThread(() -> { demo = false; web.loadUrl(START + "#aendern"); }); }

        /** Nur die zwei Seiten der App, nur vollstaendige HTML-Seiten. */
        @JavascriptInterface
        public void demoMerken(String name, String inhalt) {
            if (!("app".equals(name) || "ablauf".equals(name)) || inhalt == null || inhalt.length() < 2000
                    || !inhalt.contains("<html") || inhalt.length() > 5_000_000) return;
            try (FileOutputStream aus = new FileOutputStream(demoDatei(name))) {
                aus.write(inhalt.getBytes(StandardCharsets.UTF_8));
                prefs.edit().putLong("demo_zeit", System.currentTimeMillis()).apply();
            } catch (Exception ignored) {
            }
        }

        /** Datum des Demo-Stands (leer = gibt es noch nicht). */
        @JavascriptInterface
        public String demoDa() {
            if (prefs.getString("adresse", "").isEmpty() || !demoDatei("app").exists() || !demoDatei("ablauf").exists()) return "";
            return new java.text.SimpleDateFormat("d.M. HH:mm", java.util.Locale.GERMANY)
                    .format(new java.util.Date(prefs.getLong("demo_zeit", 0)));
        }

        @JavascriptInterface
        public void demoStarten() {
            runOnUiThread(() -> {
                if (demoDa().isEmpty()) return;
                demo = true;
                uhr.removeCallbacks(waechter);
                web.loadUrl("http://" + prefs.getString("adresse", "") + "/app?demo=1");
            });
        }

        @JavascriptInterface
        public void demoEnde() { runOnUiThread(() -> { demo = false; laden(); }); }
    }

    @Override
    protected void onSaveInstanceState(Bundle aus) {
        super.onSaveInstanceState(aus);
        web.saveState(aus);
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
