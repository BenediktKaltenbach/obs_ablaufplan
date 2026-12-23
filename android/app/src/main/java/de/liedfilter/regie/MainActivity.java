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
import android.webkit.ValueCallback;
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
    // Datei vom Handy (Medien hinzufuegen, Nutzer 23.12.2026): <input type=file> braucht in der WebView das hier
    private static final int DATEI_WAHL = 7;
    private ValueCallback<Uri[]> dateiRueckruf;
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

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> rueckruf, FileChooserParams params) {
                if (dateiRueckruf != null) dateiRueckruf.onReceiveValue(null);
                dateiRueckruf = rueckruf;
                try {
                    startActivityForResult(params.createIntent(), DATEI_WAHL);
                } catch (Exception e) {
                    dateiRueckruf = null;
                    return false;
                }
                return true;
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

    /** Netze, die in Kirchen und zu Hause ueblich sind (Fritz!Box, Gastnetz, Telekom ...): zweite Runde der Suche. */
    private static final String[] UEBLICH = {"192.168.178.", "192.168.179.", "192.168.0.", "192.168.1.", "192.168.2.", "192.168.188."};

    /** Netze "192.168.178.", in denen das Handy per WLAN/LAN steckt (auch groessere als 256 Adressen, hoechstens 4x).
     *  Mobilfunk und VPN zaehlen nicht: dort wird nie gesucht. */
    private java.util.List<String> eigeneNetze() {
        java.util.List<String> netze = new java.util.ArrayList<>();
        try {
            for (java.net.NetworkInterface n : java.util.Collections.list(java.net.NetworkInterface.getNetworkInterfaces())) {
                if (!n.isUp() || n.isLoopback() || n.getName().matches("(v4-)?(rmnet|ccmni|pdp|clat|wwan|tun|ppp|dummy).*")) continue;
                for (java.net.InterfaceAddress ia : n.getInterfaceAddresses()) {
                    java.net.InetAddress a = ia.getAddress();
                    if (!(a instanceof java.net.Inet4Address) || !a.isSiteLocalAddress()) continue;
                    byte[] b = a.getAddress();
                    int teile = 1 << Math.max(0, Math.min(2, 24 - ia.getNetworkPrefixLength()));
                    int dritte = b[2] & 0xFF, erste = dritte - dritte % teile;
                    String vorn = (b[0] & 0xFF) + "." + (b[1] & 0xFF) + ".";
                    if (!netze.contains(vorn + dritte + ".")) netze.add(vorn + dritte + ".");
                    for (int i = 0; i < teile; i++)
                        if (!netze.contains(vorn + (erste + i) + ".")) netze.add(vorn + (erste + i) + ".");
                }
            }
        } catch (Exception ignored) {
        }
        return netze;
    }

    /** Was ist unter der Adresse? {"ok", Rechnername} | {"zeit"} niemand da | {"zu"} Rechner da, Plugin nicht |
     *  {"anderes"} etwas anderes. (/app/apk-version gibt es ohne Anmeldung) */
    private String[] nachsehen(String adr, int verbindenMs) {
        java.net.HttpURLConnection c = null;
        try {
            c = (java.net.HttpURLConnection) new java.net.URL("http://" + adr + "/app/apk-version").openConnection();
            c.setConnectTimeout(verbindenMs);
            c.setReadTimeout(2500);
            c.setInstanceFollowRedirects(false);
            if (c.getResponseCode() != 200) return new String[]{"anderes", ""};
            byte[] b = new byte[1000];
            int n = 0, r;
            java.io.InputStream ein = c.getInputStream();
            while (n < b.length && (r = ein.read(b, n, b.length - n)) > 0) n += r;
            org.json.JSONObject o = new org.json.JSONObject(new String(b, 0, n, StandardCharsets.UTF_8));
            if (!o.has("version") || !o.has("datum")) return new String[]{"anderes", ""};
            return new String[]{"ok", o.optString("rechner", "")};
        } catch (java.net.ConnectException e) {
            return new String[]{String.valueOf(e.getMessage()).contains("ECONNREFUSED") ? "zu" : "zeit", ""};
        } catch (java.io.IOException e) {
            return new String[]{"zeit", ""};
        } catch (Exception e) {
            return new String[]{"anderes", ""};
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private static String saubereAdresse(String a) {
        a = a.trim().replaceFirst("^https?://", "").replaceFirst("/.*$", "");
        return a.isEmpty() || a.contains(":") ? a : a + ":8766";
    }

    /** Funktion der Startseite aufrufen - nur wenn sie noch zu sehen ist. */
    private void anSeite(String js) {
        runOnUiThread(() -> {
            String u = web.getUrl();
            if (u != null && u.startsWith(START)) web.evaluateJavascript(js, null);
        });
    }

    private volatile int suchNr = 0;

    /** Alle Adressen der Netze ansehen; Treffer und Fortschritt gehen sofort an die Startseite. */
    private int durchsuchen(java.util.List<String> netze, int nr, int runde) {
        java.util.concurrent.atomic.AtomicInteger fertig = new java.util.concurrent.atomic.AtomicInteger();
        java.util.concurrent.atomic.AtomicInteger treffer = new java.util.concurrent.atomic.AtomicInteger();
        int gesamt = netze.size() * 254;
        java.util.concurrent.ExecutorService pool = java.util.concurrent.Executors.newFixedThreadPool(64);
        for (String netz : netze)
            for (int i = 1; i < 255; i++) {
                final String adr = netz + i + ":8766";
                pool.execute(() -> {
                    if (nr != suchNr) return;
                    String[] e = nachsehen(adr, 900);
                    if (nr != suchNr) return;
                    if ("ok".equals(e[0])) {
                        treffer.incrementAndGet();
                        anSeite("suchTreffer(" + org.json.JSONObject.quote(adr) + "," + org.json.JSONObject.quote(e[1]) + ")");
                    }
                    int n = fertig.incrementAndGet();
                    if (n % 16 == 0) anSeite("suchFortschritt(" + (100 * n / gesamt) + "," + runde + ")");
                });
            }
        pool.shutdown();
        try {
            pool.awaitTermination(60, java.util.concurrent.TimeUnit.SECONDS);
        } catch (InterruptedException ignored) {
        }
        return treffer.get();
    }

    /** Fuer die Startseite (Adresse) und die App-Seite (Version fuer den Update-Hinweis). */
    class Bruecke {
        @JavascriptInterface
        public int version() { return MainActivity.this.version(); }

        @JavascriptInterface
        public String adresse() { return prefs.getString("adresse", ""); }

        /** Adresse merken und die App oeffnen. (Nicht ueber die Startseite: loadUrl mit nur anderem #... laedt sie
         *  nicht neu - bis 23.12.2026 tat „Verbinden“ deshalb sichtbar nichts und die alte Adresse blieb.) */
        @JavascriptInterface
        public void verbinde(String adr) {
            String a = saubereAdresse(adr);
            if (a.isEmpty()) return;
            suchNr++;  // laufende Suche beenden
            prefs.edit().putString("adresse", a).apply();
            runOnUiThread(MainActivity.this::appOeffnen);
        }

        /** Eine Adresse ansehen; Antwort an pruefErgebnis(adresse, was, rechnername). */
        @JavascriptInterface
        public void pruefen(String adr) {
            String a = saubereAdresse(adr);
            new Thread(() -> {
                String[] e = nachsehen(a, 3000);
                anSeite("pruefErgebnis(" + org.json.JSONObject.quote(a) + ",'" + e[0] + "'," + org.json.JSONObject.quote(e[1]) + ")");
            }).start();
        }

        /** Regie-Plugin suchen: erst alle Adressen der eigenen Netze, ohne Treffer auch die ueblichen anderen Netze
         *  und das der letzten Adresse. Meldet suchTreffer/suchFortschritt und am Ende suchEnde(netze). */
        @JavascriptInterface
        public void suchen() {
            final int nr = ++suchNr;
            new Thread(() -> {
                java.util.List<String> netze = eigeneNetze();
                if (!netze.isEmpty() && durchsuchen(netze, nr, 1) == 0 && nr == suchNr) {
                    java.util.List<String> andere = new java.util.ArrayList<>();
                    String alt = prefs.getString("adresse", "");
                    if (alt.matches("(10|192\\.168|172\\.(1[6-9]|2\\d|3[01]))\\..*")) andere.add(alt.substring(0, alt.lastIndexOf('.') + 1));
                    for (String n : UEBLICH) if (!andere.contains(n)) andere.add(n);
                    andere.removeAll(netze);
                    durchsuchen(andere, nr, 2);
                }
                if (nr == suchNr) anSeite("suchEnde(" + org.json.JSONObject.quote(android.text.TextUtils.join(", ", netze)) + ")");
            }).start();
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
    protected void onActivityResult(int anfrage, int ergebnis, Intent daten) {
        if (anfrage == DATEI_WAHL && dateiRueckruf != null) {
            dateiRueckruf.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(ergebnis, daten));
            dateiRueckruf = null;
            return;
        }
        super.onActivityResult(anfrage, ergebnis, daten);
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
