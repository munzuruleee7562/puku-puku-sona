package com.meha.pukupukusona;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.Locale;
import java.util.Set;

public class MainActivity extends Activity implements SensorEventListener {

    private static final int REQ_RECORD_AUDIO = 2001;

    private FrameLayout rootLayout;
    private WebView webView;
    private TextToSpeech tts;
    private boolean ttsReady = false;
    private boolean isSpeaking = false;

    private SpeechRecognizer speechRecognizer;
    private Intent recognizerIntent;
    private boolean alwaysListenEnabled = true;
    private boolean isListeningNow = false;
    private boolean isActivityResumed = false;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private Runnable restartListenRunnable;

    private float currentPitch = 1.14f;
    private float currentRate = 0.98f;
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

        // Root container with proper WindowInsets so Android 15 status bar NEVER overlaps the app header!
        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.parseColor("#0F172A"));
        rootLayout.setFitsSystemWindows(true);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            rootLayout.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override
                public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                    Insets sysBars = insets.getInsets(WindowInsets.Type.systemBars());
                    v.setPadding(sysBars.left, sysBars.top, sysBars.right, sysBars.bottom);
                    return WindowInsets.CONSUMED;
                }
            });
        }

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#0F172A"));
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setMediaPlaybackRequiresUserGesture(false);

        webView.setWebViewClient(new WebViewClient());
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        request.grant(request.getResources());
                    }
                });
            }
        });
        webView.addJavascriptInterface(new PukuBridge(), "AndroidBridge");

        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(rootLayout);

        initTts();
        initSensors();
        initSilentSpeechRecognizer();

        webView.loadUrl("file:///android_asset/meha.html");

        // Request microphone permission cleanly once
        if (!hasMicPermission()) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_RECORD_AUDIO);
        }
    }

    private boolean hasMicPermission() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.M ||
                checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    private void initTts() {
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
                            isSpeaking = true;
                            pauseListeningInternal();
                            evalJs("window.onNativeTtsStart && window.onNativeTtsStart();");
                        }

                        @Override
                        public void onDone(String utteranceId) {
                            isSpeaking = false;
                            evalJs("window.onNativeTtsDone && window.onNativeTtsDone();");
                            if (alwaysListenEnabled && isActivityResumed) {
                                scheduleRestartListening(450);
                            }
                        }

                        @Override
                        public void onError(String utteranceId) {
                            isSpeaking = false;
                            evalJs("window.onNativeTtsDone && window.onNativeTtsDone();");
                            if (alwaysListenEnabled && isActivityResumed) {
                                scheduleRestartListening(600);
                            }
                        }
                    });
                    ttsReady = true;
                }
            }
        });
    }

    private void initSensors() {
        sensorManager = (SensorManager) getSystemService(Context.SENSOR_SERVICE);
        if (sensorManager != null) {
            accelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        }
    }

    private void initSilentSpeechRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            evalJs("window.onNativeMicState && window.onNativeMicState('unavailable');");
            return;
        }
        recognizerIntent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "bn-BD");
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "bn-BD");
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true);
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3);
        recognizerIntent.putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, getPackageName());

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this);
        speechRecognizer.setRecognitionListener(new RecognitionListener() {
            @Override
            public void onReadyForSpeech(Bundle params) {
                isListeningNow = true;
                evalJs("window.onNativeMicState && window.onNativeMicState('listening');");
            }

            @Override
            public void onBeginningOfSpeech() {
                evalJs("window.onNativeMicState && window.onNativeMicState('hearing');");
            }

            @Override
            public void onRmsChanged(float rmsdB) {
                float lvl = Math.max(0f, Math.min(1f, (rmsdB + 2f) / 10f));
                evalJs(String.format(Locale.US, "window.onNativeRms && window.onNativeRms(%.2f);", lvl));
            }

            @Override
            public void onBufferReceived(byte[] buffer) {}

            @Override
            public void onEndOfSpeech() {
                isListeningNow = false;
            }

            @Override
            public void onError(int error) {
                isListeningNow = false;
                if (alwaysListenEnabled && isActivityResumed && !isSpeaking) {
                    long delay = (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY) ? 1000 : 500;
                    scheduleRestartListening(delay);
                }
            }

            @Override
            public void onResults(Bundle results) {
                isListeningNow = false;
                ArrayList<String> matches = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (matches != null && !matches.isEmpty()) {
                    String spoken = matches.get(0);
                    String safe = escapeJs(spoken);
                    evalJs("window.onNativeSpeechResult && window.onNativeSpeechResult('" + safe + "');");
                }
                if (alwaysListenEnabled && isActivityResumed && !isSpeaking) {
                    scheduleRestartListening(350);
                }
            }

            @Override
            public void onPartialResults(Bundle partialResults) {
                ArrayList<String> matches = partialResults.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                if (matches != null && !matches.isEmpty()) {
                    String safe = escapeJs(matches.get(0));
                    evalJs("window.onNativeSpeechPartial && window.onNativeSpeechPartial('" + safe + "');");
                }
            }

            @Override
            public void onEvent(int eventType, Bundle params) {}
        });
    }

    private void muteRecognitionBeep(boolean mute) {
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                am.adjustStreamVolume(AudioManager.STREAM_NOTIFICATION,
                        mute ? AudioManager.ADJUST_MUTE : AudioManager.ADJUST_UNMUTE, 0);
            }
        } catch (Exception ignored) {}
    }

    private void startListeningInternal() {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                if (!alwaysListenEnabled || !isActivityResumed || isSpeaking || !hasMicPermission()) return;
                if (speechRecognizer == null) {
                    initSilentSpeechRecognizer();
                }
                if (speechRecognizer == null || isListeningNow) return;
                try {
                    speechRecognizer.cancel();
                    speechRecognizer.startListening(recognizerIntent);
                } catch (Exception e) {
                    scheduleRestartListening(900);
                }
            }
        });
    }

    private void pauseListeningInternal() {
        mainHandler.post(new Runnable() {
            @Override
            public void run() {
                if (restartListenRunnable != null) {
                    mainHandler.removeCallbacks(restartListenRunnable);
                }
                isListeningNow = false;
                if (speechRecognizer != null) {
                    try {
                        speechRecognizer.cancel();
                    } catch (Exception ignored) {}
                }
            }
        });
    }

    private void scheduleRestartListening(long delayMs) {
        if (restartListenRunnable != null) {
            mainHandler.removeCallbacks(restartListenRunnable);
        }
        restartListenRunnable = new Runnable() {
            @Override
            public void run() {
                startListeningInternal();
            }
        };
        mainHandler.postDelayed(restartListenRunnable, delayMs);
    }

    private String escapeJs(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ");
    }

    private void evalJs(final String script) {
        mainHandler.post(new Runnable() {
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
                isSpeaking = true;
                pauseListeningInternal();
                tts.setPitch(currentPitch);
                tts.setSpeechRate(currentRate);
                Bundle params = new Bundle();
                tts.speak(text, TextToSpeech.QUEUE_FLUSH, params, "puku_utt");
            }
        }

        @JavascriptInterface
        public void setAlwaysListen(boolean enabled) {
            alwaysListenEnabled = enabled;
            if (enabled) {
                if (!hasMicPermission()) {
                    mainHandler.post(new Runnable() {
                        @Override
                        public void run() {
                            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_RECORD_AUDIO);
                        }
                    });
                } else {
                    startListeningInternal();
                }
            } else {
                pauseListeningInternal();
                evalJs("window.onNativeMicState && window.onNativeMicState('paused');");
            }
        }

        @JavascriptInterface
        public void startVoiceInput() {
            alwaysListenEnabled = true;
            setAlwaysListen(true);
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
                    } catch (Exception ignored) {}
                }
            }
        }

        @JavascriptInterface
        public void openPhoneTtsSettings() {
            mainHandler.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        startActivity(new Intent("com.android.settings.TTS_SETTINGS"));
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
            } catch (Exception ignored) {}
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD_AUDIO && grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            if (alwaysListenEnabled) {
                startListeningInternal();
            }
        } else {
            evalJs("window.onNativeMicState && window.onNativeMicState('denied');");
        }
    }

    @Override
    public void onSensorChanged(SensorEvent event) {
        if (event.sensor.getType() == Sensor.TYPE_ACCELEROMETER) {
            long now = System.currentTimeMillis();
            if (now - lastSensorPushMs < 70) return;
            lastSensorPushMs = now;
            evalJs(String.format(Locale.US,
                    "window.onNativeSensor && window.onNativeSensor(%.2f, %.2f, %.2f);",
                    event.values[0], event.values[1], event.values[2]));
        }
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {}

    @Override
    protected void onResume() {
        super.onResume();
        isActivityResumed = true;
        if (sensorManager != null && accelerometer != null) {
            sensorManager.registerListener(this, accelerometer, SensorManager.SENSOR_DELAY_GAME);
        }
        if (alwaysListenEnabled && hasMicPermission() && !isSpeaking) {
            scheduleRestartListening(400);
        }
    }

    @Override
    protected void onPause() {
        isActivityResumed = false;
        pauseListeningInternal();
        if (sensorManager != null) {
            sensorManager.unregisterListener(this);
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        pauseListeningInternal();
        if (speechRecognizer != null) {
            speechRecognizer.destroy();
            speechRecognizer = null;
        }
        if (tts != null) {
            tts.stop();
            tts.shutdown();
        }
        super.onDestroy();
    }
}
