package com.meha.pukupukusona;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Build;
import android.os.Bundle;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.speech.RecognizerIntent;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Locale;
import java.util.Set;

public class MainActivity extends Activity implements SensorEventListener {

    private static final int REQ_VOICE_INPUT = 1001;

    private WebView webView;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private float currentPitch = 1.15f;
    private float currentRate = 0.96f;
    private SensorManager sensorManager;
    private Sensor accelerometer;
    private long lastSensorPushMs = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Window window = getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            window.setStatusBarColor(Color.parseColor("#0F172A"));
            window.setNavigationBarColor(Color.parseColor("#090D16"));
        }

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#0F172A"));
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setMediaPlaybackRequiresUserGesture(false);

        webView.setWebViewClient(new WebViewClient());
        webView.setWebChromeClient(new WebChromeClient());
        webView.addJavascriptInterface(new PukuBridge(), "AndroidBridge");

        setContentView(webView);

        tts = new TextToSpeech(this, new TextToSpeech.OnInitListener() {
            @Override
            public void onInit(int status) {
                if (status == TextToSpeech.SUCCESS) {
                    Locale bnBD = new Locale("bn", "BD");
                    int res = tts.setLanguage(bnBD);
                    if (res == TextToSpeech.LANG_MISSING_DATA || res == TextToSpeech.LANG_NOT_SUPPORTED) {
                        tts.setLanguage(new Locale("bn"));
                    }
                    tts.setPitch(currentPitch);
                    tts.setSpeechRate(currentRate);
                    tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override
                        public void onStart(String utteranceId) {
                            evalJs("window.onNativeTtsStart && window.onNativeTtsStart();");
                        }

                        @Override
                        public void onDone(String utteranceId) {
                            evalJs("window.onNativeTtsDone && window.onNativeTtsDone();");
                        }

                        @Override
                        public void onError(String utteranceId) {
                            evalJs("window.onNativeTtsDone && window.onNativeTtsDone();");
                        }
                    });
                    ttsReady = true;
                }
            }
        });

        sensorManager = (SensorManager) getSystemService(Context.SENSOR_SERVICE);
        if (sensorManager != null) {
            accelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        }

        webView.loadUrl("file:///android_asset/meha.html");
    }

    private void evalJs(final String script) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (webView != null) {
                    webView.evaluateJavascript(script, null);
                }
            }
        });
    }

    public class PukuBridge {
        @JavascriptInterface
        public void speakBangla(String text) {
            if (ttsReady && tts != null && text != null) {
                tts.setPitch(currentPitch);
                tts.setSpeechRate(currentRate);
                Bundle params = new Bundle();
                tts.speak(text, TextToSpeech.QUEUE_FLUSH, params, "puku_utt");
            }
        }

        @JavascriptInterface
        public void setVoiceStyle(float pitch, float rate, int variantIndex) {
            currentPitch = Math.max(0.5f, Math.min(2.0f, pitch));
            currentRate = Math.max(0.5f, Math.min(1.8f, rate));
            if (ttsReady && tts != null) {
                tts.setPitch(currentPitch);
                tts.setSpeechRate(currentRate);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    try {
                        Set<Voice> voices = tts.getVoices();
                        if (voices != null) {
                            ArrayList<Voice> bnVoices = new ArrayList<>();
                            for (Voice v : voices) {
                                if (v.getLocale() != null && v.getLocale().getLanguage().startsWith("bn")) {
                                    bnVoices.add(v);
                                }
                            }
                            if (!bnVoices.isEmpty()) {
                                Voice chosen = bnVoices.get(Math.abs(variantIndex) % bnVoices.size());
                                tts.setVoice(chosen);
                            }
                        }
                    } catch (Exception ignored) {
                    }
                }
            }
        }

        @JavascriptInterface
        public void openPhoneTtsSettings() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    try {
                        Intent intent = new Intent("com.android.settings.TTS_SETTINGS");
                        startActivity(intent);
                    } catch (Exception e) {
                        Toast.makeText(MainActivity.this,
                                "Settings > Accessibility > Text-to-speech থেকে কণ্ঠ বদলানো যাবে",
                                Toast.LENGTH_LONG).show();
                    }
                }
            });
        }

        @JavascriptInterface
        public void vibrate(int durationMs) {
            try {
                Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
                if (vib != null && vib.hasVibrator()) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        vib.vibrate(VibrationEffect.createOneShot(
                                Math.max(20, durationMs),
                                VibrationEffect.DEFAULT_AMPLITUDE));
                    } else {
                        vib.vibrate(Math.max(20, durationMs));
                    }
                }
            } catch (Exception ignored) {
            }
        }

        @JavascriptInterface
        public void startVoiceInput() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                            RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "bn-BD");
                    intent.putExtra(RecognizerIntent.EXTRA_PROMPT, "মেহা সোনা, পুকুকে বলো...");
                    try {
                        startActivityForResult(intent, REQ_VOICE_INPUT);
                    } catch (ActivityNotFoundException e) {
                        Toast.makeText(MainActivity.this,
                                "ফোনে Google Voice Typing চালু নেই",
                                Toast.LENGTH_SHORT).show();
                        evalJs("window.onNativeSpeechResult && window.onNativeSpeechResult('');");
                    }
                }
            });
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_VOICE_INPUT) {
            String spoken = "";
            if (resultCode == RESULT_OK && data != null) {
                ArrayList<String> matches = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
                if (matches != null && !matches.isEmpty()) {
                    spoken = matches.get(0);
                }
            }
            String safe = spoken.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ");
            evalJs("window.onNativeSpeechResult && window.onNativeSpeechResult('" + safe + "');");
        }
    }

    @Override
    public void onSensorChanged(SensorEvent event) {
        if (event.sensor.getType() == Sensor.TYPE_ACCELEROMETER) {
            long now = System.currentTimeMillis();
            if (now - lastSensorPushMs < 70) return;
            lastSensorPushMs = now;
            float ax = event.values[0];
            float ay = event.values[1];
            float az = event.values[2];
            evalJs(String.format(Locale.US,
                    "window.onNativeSensor && window.onNativeSensor(%.2f, %.2f, %.2f);",
                    ax, ay, az));
        }
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (sensorManager != null && accelerometer != null) {
            sensorManager.registerListener(this, accelerometer, SensorManager.SENSOR_DELAY_GAME);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (sensorManager != null) {
            sensorManager.unregisterListener(this);
        }
    }

    @Override
    protected void onDestroy() {
        if (tts != null) {
            tts.stop();
            tts.shutdown();
        }
        super.onDestroy();
    }
}
