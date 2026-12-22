package de.liedfilter.regie;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * Schlanke Huelle um die Handy-App des Regie-Plugins: Die Seiten kommen immer vom Rechner
 * (http://ADRESSE/app), werden also mit dem Plugin aktuell. Die App selbst merkt sich nur die Adresse,
 * haelt den Bildschirm an und zeigt alles ohne Browserleiste.
 */
public class MainActivity extends Activity {
    private static final String START = "file:///android_asset/start.html";
    private WebView web;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle zustand) {
        super.onCreate(zustand);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences("regie", MODE_PRIVATE);
        web = new WebView(this);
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
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame())
                    v.loadUrl(START + "#fehler=" + Uri.encode(prefs.getString("adresse", "")));
            }
        });
        web.setDownloadListener((url, ua, cd, typ, laenge) ->
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))));
        if (zustand != null) web.restoreState(zustand);
        else laden();
    }

    private int version() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionCode;
        } catch (Exception e) {
            return 0;
        }
    }

    private void laden() {
        String adr = prefs.getString("adresse", "");
        web.loadUrl(adr.isEmpty() ? START : "http://" + adr + "/app");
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
        public void adresseAendern() { runOnUiThread(() -> web.loadUrl(START + "#aendern")); }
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
