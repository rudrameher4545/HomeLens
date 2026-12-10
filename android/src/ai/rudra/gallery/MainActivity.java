package ai.rudra.gallery;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.SslErrorHandler;
import android.webkit.URLUtil;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

/**
 * HomeLens for Android: a full-screen window onto the gallery running on your Mac.
 * Photos stay on the Mac; this app only shows them over your own Wi-Fi, over HTTPS.
 */
public class MainActivity extends Activity {
    private WebView web;
    private LinearLayout setup;
    private EditText address;
    private TextView message;
    private ProgressBar spinner;
    private SharedPreferences prefs;
    private X509Certificate galleryCa;
    private boolean loaded;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (getActionBar() != null) getActionBar().hide();
        prefs = getSharedPreferences("gallery", MODE_PRIVATE);
        galleryCa = loadCa();
        applyBarColors();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(bg());

        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setTextZoom(100);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.setBackgroundColor(bg());
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new WebChromeClient());
        web.addJavascriptInterface(new Bridge(), "RudraAndroid");
        web.setDownloadListener((url, ua, disposition, mime, len) -> download(url, disposition, mime));
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));

        spinner = new ProgressBar(this);
        FrameLayout.LayoutParams sp = new FrameLayout.LayoutParams(dp(36), dp(36), Gravity.CENTER);
        root.addView(spinner, sp);

        setup = buildSetup();
        root.addView(setup, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        String url = prefs.getString("url", null);
        if (saved != null) {
            web.restoreState(saved);
            setup.setVisibility(View.GONE);
        } else if (url == null) {
            showSetup(null);
        } else {
            open(url);
        }
    }

    // ---------------------------------------------------------------- navigation

    private void open(String url) {
        loaded = false;
        setup.setVisibility(View.GONE);
        spinner.setVisibility(View.VISIBLE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(url);
    }

    @Override
    public void onBackPressed() {
        if (setup.getVisibility() == View.VISIBLE && loaded) {
            setup.setVisibility(View.GONE);
        } else if (setup.getVisibility() != View.VISIBLE && web.canGoBack()) {
            web.goBack();                       // the gallery closes photos and sheets on Back
        } else {
            moveTaskToBack(true);               // like a normal app: stay open in the background
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
            Uri u = req.getUrl();
            Uri home = Uri.parse(prefs.getString("url", ""));
            if (u.getHost() != null && u.getHost().equals(home.getHost()) && u.getPort() == home.getPort()) return false;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, u));
            } catch (Exception ignored) {
            }
            return true;
        }

        @Override
        public void onPageFinished(WebView v, String url) {
            loaded = true;
            spinner.setVisibility(View.GONE);
            CookieManager.getInstance().flush();
        }

        @Override
        public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
            if (req.isForMainFrame()) {
                spinner.setVisibility(View.GONE);
                showSetup("Can't reach the gallery (" + err.getDescription() + ").\n"
                        + "Is your host device awake and running HomeLens? Check that both devices use the same Wi-Fi.");
            }
        }

        /**
         * Only reached if the platform did not already trust the chain. Proceeds solely when the server
         * certificate is valid, issued for this host and signed by the gallery's own CA; anything else is refused.
         */
        @Override
        public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
            boolean ok = false;
            try {
                X509Certificate leaf = e.getCertificate().getX509Certificate();
                if (galleryCa != null && leaf != null
                        && !e.hasError(SslError.SSL_IDMISMATCH)
                        && !e.hasError(SslError.SSL_EXPIRED)
                        && !e.hasError(SslError.SSL_NOTYETVALID)
                        && !e.hasError(SslError.SSL_DATE_INVALID)) {
                    leaf.checkValidity();
                    leaf.verify(galleryCa.getPublicKey());
                    ok = true;
                }
            } catch (Exception ignored) {
                ok = false;
            }
            if (ok) {
                h.proceed();
            } else {
                h.cancel();
                spinner.setVisibility(View.GONE);
                showSetup("This address did not present the gallery's certificate, so the app refused to connect.");
            }
        }
    }

    // ---------------------------------------------------------------- setup screen

    private LinearLayout buildSetup() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(dp(28), dp(28), dp(28), dp(28));
        box.setBackgroundColor(bg());
        box.setClickable(true);

        TextView title = new TextView(this);
        title.setText("HomeLens");
        title.setTextSize(30);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextColor(fg());
        box.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Your photo library on your local Wi-Fi.");
        sub.setTextSize(15);
        sub.setTextColor(muted());
        sub.setPadding(0, dp(4), 0, dp(28));
        box.addView(sub);

        TextView label = new TextView(this);
        label.setText("Gallery address");
        label.setTextSize(13);
        label.setTextColor(muted());
        label.setPadding(dp(4), 0, 0, dp(6));
        box.addView(label);

        address = new EditText(this);
        address.setSingleLine(true);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_GO);
        address.setTextSize(17);
        address.setTextColor(fg());
        address.setHintTextColor(muted());
        address.setHint(getString(R.string.default_url));
        address.setPadding(dp(16), dp(14), dp(16), dp(14));
        address.setBackground(round(card(), 14));
        address.setOnEditorActionListener((v, id, ev) -> {
            if (id == EditorInfo.IME_ACTION_GO || (ev != null && ev.getKeyCode() == KeyEvent.KEYCODE_ENTER)) {
                connect();
                return true;
            }
            return false;
        });
        box.addView(address, new LinearLayout.LayoutParams(-1, -2));

        message = new TextView(this);
        message.setTextSize(14);
        message.setTextColor(0xFFFF6B5E);
        message.setPadding(dp(4), dp(10), dp(4), 0);
        box.addView(message);

        Button go = new Button(this);
        go.setText("Connect");
        go.setAllCaps(false);
        go.setTextSize(17);
        go.setTextColor(Color.WHITE);
        go.setBackground(round(0xFF0A84FF, 26));
        go.setOnClickListener(v -> connect());
        LinearLayout.LayoutParams gp = new LinearLayout.LayoutParams(-1, dp(52));
        gp.topMargin = dp(20);
        box.addView(go, gp);

        TextView help = new TextView(this);
        help.setText("It is the \"Wi-Fi:\" address your host device shows when the gallery starts (./start.sh).");
        help.setTextSize(13);
        help.setTextColor(muted());
        help.setPadding(dp(4), dp(18), dp(4), 0);
        box.addView(help);
        return box;
    }

    private void showSetup(String error) {
        String url = prefs.getString("url", getString(R.string.default_url));
        address.setText(url);
        address.setSelection(address.getText().length());
        message.setText(error == null ? "" : error);
        message.setVisibility(error == null ? View.GONE : View.VISIBLE);
        setup.setVisibility(View.VISIBLE);
    }

    private void connect() {
        String a = address.getText().toString().trim();
        if (a.isEmpty()) a = getString(R.string.default_url);
        if (a.startsWith("http://")) a = "https://" + a.substring(7);
        if (!a.startsWith("https://")) a = "https://" + a;
        Uri u = Uri.parse(a);
        if (u.getHost() == null) {
            message.setText("That doesn't look like an address.");
            message.setVisibility(View.VISIBLE);
            return;
        }
        if (u.getPort() == -1) a = "https://" + u.getHost() + ":8080";
        else a = "https://" + u.getHost() + ":" + u.getPort();
        a = a + "/";
        prefs.edit().putString("url", a).apply();
        open(a);
    }

    // ---------------------------------------------------------------- downloads

    /** "Download original" saves the file into Pictures/HomeLens on the phone. */
    private void download(String url, String disposition, String mime) {
        Toast.makeText(this, "Downloading…", Toast.LENGTH_SHORT).show();
        final String cookie = CookieManager.getInstance().getCookie(url);
        final String name = URLUtil.guessFileName(url, disposition, mime);
        new Thread(() -> {
            String result;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                if (cookie != null) c.setRequestProperty("Cookie", cookie);
                c.setConnectTimeout(15000);
                c.setReadTimeout(60000);
                if (c.getResponseCode() != 200) throw new Exception("HTTP " + c.getResponseCode());
                String type = c.getContentType() != null ? c.getContentType() : (mime != null ? mime : "image/jpeg");
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
                cv.put(MediaStore.MediaColumns.MIME_TYPE, type);
                cv.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/HomeLens");
                ContentResolver r = getContentResolver();
                Uri dest = r.insert(type.startsWith("image/")
                        ? MediaStore.Images.Media.EXTERNAL_CONTENT_URI
                        : MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                if (dest == null) throw new Exception("no storage");
                try (InputStream in = c.getInputStream(); OutputStream out = r.openOutputStream(dest)) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                }
                result = "Saved to Pictures/HomeLens";
            } catch (Exception e) {
                result = "Download failed: " + e.getMessage();
            }
            final String msg = result;
            runOnUiThread(() -> Toast.makeText(this, msg, Toast.LENGTH_LONG).show());
        }).start();
    }

    // ---------------------------------------------------------------- ChatGPT share

    /** Called from the gallery page ("Edit with ChatGPT"). Only gallery URLs are fetched. */
    private class Bridge {
        @JavascriptInterface
        public void shareToChatGPT(String url, String prompt, String filename) {
            Uri u = Uri.parse(url);
            Uri home = Uri.parse(prefs.getString("url", ""));
            if (!"https".equals(u.getScheme()) || u.getHost() == null || !u.getHost().equals(home.getHost())
                    || u.getPort() != home.getPort()) return;
            runOnUiThread(() -> Toast.makeText(MainActivity.this, "Opening ChatGPT…", Toast.LENGTH_SHORT).show());
            final String cookie = CookieManager.getInstance().getCookie(url);
            new Thread(() -> {
                try {
                    HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                    if (cookie != null) c.setRequestProperty("Cookie", cookie);
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(60000);
                    if (c.getResponseCode() != 200) throw new Exception("HTTP " + c.getResponseCode());
                    String type = c.getContentType() != null ? c.getContentType() : "image/jpeg";
                    String ext = type.contains("png") ? ".png" : type.contains("webp") ? ".webp" : ".jpg";
                    String base = filename == null ? "photo" : filename.replaceAll("\\.[^.]+$", "").replaceAll("[^A-Za-z0-9_-]", "_");
                    File dir = new File(getCacheDir(), "share");
                    File[] old = dir.listFiles();
                    if (old != null) for (File f : old) f.delete();          // keep only the latest shared photo
                    dir.mkdirs();
                    File out = new File(dir, (base.isEmpty() ? "photo" : base) + ext);
                    try (InputStream in = c.getInputStream(); OutputStream o = new FileOutputStream(out)) {
                        byte[] buf = new byte[65536];
                        int n;
                        while ((n = in.read(buf)) > 0) o.write(buf, 0, n);
                    }
                    Uri share = ShareProvider.uriFor(out.getName());
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType(type.split(";")[0]);
                    send.putExtra(Intent.EXTRA_STREAM, share);
                    if (prompt != null && !prompt.isEmpty()) send.putExtra(Intent.EXTRA_TEXT, prompt);
                    send.setClipData(ClipData.newUri(getContentResolver(), "photo", share));
                    send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    runOnUiThread(() -> {
                        copyPrompt(prompt);
                        Intent direct = new Intent(send).setPackage("com.openai.chatgpt");
                        try {
                            startActivity(direct);                           // straight into the ChatGPT app
                        } catch (Exception notInstalled) {
                            startActivity(Intent.createChooser(send, "Edit with…"));
                        }
                    });
                } catch (Exception e) {
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "Couldn't share: " + e.getMessage(), Toast.LENGTH_LONG).show());
                }
            }).start();
        }
    }

    /** ChatGPT sometimes ignores shared text, so the instruction is also on the clipboard. */
    private void copyPrompt(String prompt) {
        if (prompt == null || prompt.isEmpty()) return;
        android.content.ClipboardManager cm = (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
        if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("ChatGPT instruction", prompt));
    }

    // ---------------------------------------------------------------- lifecycle

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onPause() {
        super.onPause();
        web.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        applyBarColors();
    }

    // ---------------------------------------------------------------- helpers

    private X509Certificate loadCa() {
        try (InputStream in = getResources().openRawResource(R.raw.gallery_ca)) {
            return (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(in);
        } catch (Exception e) {
            return null;
        }
    }

    private boolean dark() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    private int bg() { return dark() ? 0xFF000000 : 0xFFFFFFFF; }
    private int fg() { return dark() ? 0xFFF5F5F7 : 0xFF1D1D1F; }
    private int muted() { return dark() ? 0xFFA1A1A6 : 0xFF6E6E73; }
    private int card() { return dark() ? 0xFF1C1C1E : 0xFFF2F2F7; }

    @SuppressWarnings("deprecation")
    private void applyBarColors() {
        getWindow().setStatusBarColor(bg());
        getWindow().setNavigationBarColor(bg());
        View d = getWindow().getDecorView();
        int f = d.getSystemUiVisibility();
        if (dark()) f &= ~(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        else f |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        d.setSystemUiVisibility(f);
    }

    private GradientDrawable round(int color, int radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
