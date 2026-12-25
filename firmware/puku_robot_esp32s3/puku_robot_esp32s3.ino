/*
 * "পুকু পুকু সোনা" (Puku Puku Sona) — ESP32-S3 Smart Desktop Pet Firmware
 * ------------------------------------------------------------------------
 * Hardware:
 *   - Board:   ESP32-S3 DevKitC-1 (N16R8) or ESP32-S3 SuperMini
 *   - Display: 1.3" SH1106 128x64 I2C OLED (SDA = GPIO 8, SCL = GPIO 9)
 *   - IMU:     MPU6050 6-Axis Gyro/Accel   (SDA = GPIO 8, SCL = GPIO 9)
 *   - Touch:   TTP223 Capacitive Touch     (OUT = GPIO 4, inside top shell)
 *   - Haptic:  3V Coin Vibration Motor     (via 2N2222 on GPIO 5)
 *   - Lift IR: TCRT5000 Reflective IR      (DO  = GPIO 6, bottom of cube)
 *   - Button:  Front Bezel Pill Button     (PIN = GPIO 7, INPUT_PULLUP)
 *   - Speaker: MAX98357A I2S Amp           (BCLK = 15, LRC = 16, DOUT = 17)
 *   - Mic:     INMP441 I2S Digital Mic     (SCK = 40, WS = 41, SD = 42)
 */

#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <U8g2lib.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <ArduinoJson.h>
#include "Audio.h" // Library: ESP32-audioI2S by Wolle (schreibfaul1)

// ===================== WIFI & BRAIN SERVER CONFIG =====================
const char* WIFI_SSID     = "YOUR_HOME_WIFI_SSID";
const char* WIFI_PASS     = "YOUR_HOME_WIFI_PASSWORD";
const char* SERVER_BASE   = "http://192.168.0.100:8765"; // Puku Brain Server IP

// ===================== GPIO PIN DEFINITIONS ===========================
#define PIN_I2C_SDA    8
#define PIN_I2C_SCL    9
#define PIN_TOUCH      4
#define PIN_VIBRATE    5
#define PIN_IR_LIFT    6   // LOW = on table, HIGH = lifted in air
#define PIN_FRONT_BTN  7   // Active LOW

#define PIN_I2S_BCLK   15
#define PIN_I2S_LRC    16
#define PIN_I2S_DOUT   17

// ===================== OBJECTS & STATE ================================
U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(U8G2_R0, /* reset=*/ U8X8_PIN_NONE);
Adafruit_MPU6050 mpu;
Audio audio;

enum AppMode { APP_FACE = 0, APP_CLOCK, APP_WEATHER, APP_DICE, APP_BREATHE };
enum FaceId {
  FACE_HAPPY = 0, FACE_NORMAL, FACE_SQUINT, FACE_LAUGH, FACE_WINK,
  FACE_LOVE, FACE_SULKY, FACE_ANGRY, FACE_SAD, FACE_WORRIED,
  FACE_SCARED, FACE_DIZZY, FACE_SICK, FACE_UPSIDE_DOWN, FACE_RELIEF,
  FACE_SLEEPING, FACE_SCREEN_MSG
};

AppMode currentApp = APP_FACE;
FaceId  currentFace = FACE_HAPPY;
int     moodScore = 85;
int     shakeCount = 0;
bool    wasLifted = false;
bool    wasUpsideDown = false;
int     diceVal = 6;

String  msgLine1 = "ki";
String  msgLine2 = "hoyeche?";
unsigned long msgUntilMs = 0;
unsigned long lastInteractMs = 0;
unsigned long lastBlinkMs = 0;
unsigned long lastWeatherSyncMs = 0;
bool    isBlinking = false;

String  cachedTime = "12:00 PM";
String  cachedTemp = "22.0C 76%";
String  cachedCond = "Dhaka Cloudy";

// ===================== HAPTIC VIBRATION ===============================
void vibratePattern(const char* mode) {
  if (strcmp(mode, "purr") == 0) {
    for (int i = 0; i < 3; i++) {
      digitalWrite(PIN_VIBRATE, HIGH); delay(45);
      digitalWrite(PIN_VIBRATE, LOW);  delay(35);
    }
  } else if (strcmp(mode, "double") == 0) {
    digitalWrite(PIN_VIBRATE, HIGH); delay(55);
    digitalWrite(PIN_VIBRATE, LOW);  delay(40);
    digitalWrite(PIN_VIBRATE, HIGH); delay(55);
    digitalWrite(PIN_VIBRATE, LOW);
  } else {
    digitalWrite(PIN_VIBRATE, HIGH); delay(45);
    digitalWrite(PIN_VIBRATE, LOW);
  }
}

// ===================== BANGLA VOICE STREAMING =========================
String urlEncode(const String& str) {
  String encoded = "";
  for (size_t i = 0; i < str.length(); i++) {
    unsigned char c = str[i];
    if (isalnum(c)) {
      encoded += (char)c;
    } else if (c == ' ') {
      encoded += "%20";
    } else {
      char buf[5];
      snprintf(buf, sizeof(buf), "%%%02X", c);
      encoded += buf;
    }
  }
  return encoded;
}

void speakBangla(const String& banglaText) {
  if (WiFi.status() != WL_CONNECTED) return;
  String ttsUrl = String(SERVER_BASE) + "/api/tts?text=" + urlEncode(banglaText);
  audio.connecttohost(ttsUrl.c_str());
}

void showScreenMessage(const String& l1, const String& l2, unsigned long durMs = 3500) {
  msgLine1 = l1;
  msgLine2 = l2;
  msgUntilMs = millis() + durMs;
  currentFace = FACE_SCREEN_MSG;
}

// ===================== 128x64 PIXEL OLED RENDERER =====================
void drawSmile(int mx, int my) {
  oled.drawBox(mx - 7, my - 1, 3, 3);
  oled.drawBox(mx - 4, my + 1, 8, 3);
  oled.drawBox(mx + 4, my - 1, 3, 3);
}

void drawFrown(int mx, int my) {
  oled.drawBox(mx - 7, my + 2, 3, 2);
  oled.drawBox(mx - 4, my,     8, 2);
  oled.drawBox(mx + 4, my + 2, 3, 2);
}

void renderOLED() {
  oled.clearBuffer();

  if (currentApp == APP_CLOCK) {
    oled.setFont(u8g2_font_logisoso18_tf);
    oled.drawStr(16, 34, cachedTime.c_str());
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(26, 54, "PUKU PUKU SONA");
    oled.sendBuffer();
    return;
  }

  if (currentApp == APP_WEATHER) {
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(24, 14, "DHAKA WEATHER");
    oled.setFont(u8g2_font_logisoso16_tf);
    oled.drawStr(14, 38, cachedTemp.c_str());
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(22, 56, cachedCond.c_str());
    oled.sendBuffer();
    return;
  }

  if (currentApp == APP_DICE) {
    oled.drawFrame(46, 10, 36, 36);
    oled.setFont(u8g2_font_logisoso18_tf);
    char dStr[4];
    snprintf(dStr, sizeof(dStr), "%d", diceVal);
    oled.drawStr(58, 37, dStr);
    oled.setFont(u8g2_font_6x12_tf);
    oled.drawStr(22, 58, "SHAKE TO ROLL!");
    oled.sendBuffer();
    return;
  }

  // Face Mode
  if (currentFace == FACE_SCREEN_MSG && millis() > msgUntilMs) {
    currentFace = FACE_HAPPY;
  }

  if (currentFace == FACE_SCREEN_MSG) {
    oled.setFont(u8g2_font_9x18B_tf);
    int w1 = oled.getStrWidth(msgLine1.c_str());
    int w2 = oled.getStrWidth(msgLine2.c_str());
    oled.drawStr((128 - w1) / 2, 26, msgLine1.c_str());
    oled.drawStr((128 - w2) / 2, 46, msgLine2.c_str());
    oled.sendBuffer();
    return;
  }

  int eh = isBlinking ? 3 : 20;
  int ey = 28 - eh / 2;

  switch (currentFace) {
    case FACE_HAPPY:
      oled.drawRBox(28, ey, 22, eh, 5);
      oled.drawRBox(78, ey, 22, eh, 5);
      drawSmile(64, 41);
      break;

    case FACE_SQUINT:
      oled.drawLine(30, 22, 46, 28); oled.drawLine(46, 28, 30, 34);
      oled.drawLine(98, 22, 82, 28); oled.drawLine(82, 28, 98, 34);
      drawSmile(64, 43);
      break;

    case FACE_SULKY:
      oled.drawRBox(22, 22, 18, 14, 4);
      oled.drawRBox(68, 22, 18, 14, 4);
      oled.drawBox(52, 44, 10, 3);
      break;

    case FACE_SCARED:
      oled.drawRFrame(30, 16, 18, 22, 5);
      oled.drawRFrame(80, 16, 18, 22, 5);
      oled.drawBox(37, 25, 5, 5);
      oled.drawBox(87, 25, 5, 5);
      oled.drawFrame(58, 42, 12, 8);
      break;

    case FACE_DIZZY:
      oled.drawCircle(39, 27, 9); oled.drawCircle(39, 27, 4);
      oled.drawCircle(89, 27, 9); oled.drawCircle(89, 27, 4);
      drawFrown(64, 44);
      break;

    case FACE_SICK:
      oled.drawLine(31, 19, 47, 35); oled.drawLine(47, 19, 31, 35);
      oled.drawLine(81, 19, 97, 35); oled.drawLine(97, 19, 81, 35);
      drawFrown(64, 45);
      break;

    case FACE_UPSIDE_DOWN:
      oled.drawRBox(28, 34, 20, 16, 4);
      oled.drawRBox(80, 34, 20, 16, 4);
      oled.drawCircle(64, 18, 5);
      break;

    case FACE_SLEEPING:
      oled.drawBox(30, 32, 18, 3);
      oled.drawBox(80, 32, 18, 3);
      oled.setFont(u8g2_font_6x12_tf);
      oled.drawStr(100, 20, "zZz");
      break;

    default:
      oled.drawRBox(29, ey, 20, eh, 5);
      oled.drawRBox(79, ey, 20, eh, 5);
      oled.drawBox(58, 43, 12, 2);
      break;
  }

  oled.sendBuffer();
}

// ===================== WEATHER & CLOCK SYNC ===========================
void syncWeatherAndTime() {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(String(SERVER_BASE) + "/api/weather");
  if (http.GET() == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, http.getString())) {
      cachedTime = doc["time_en"].as<String>();
      float tc   = doc["weather"]["temp_c"];
      int   hum  = doc["weather"]["humidity"];
      cachedTemp = String(tc, 1) + "C " + String(hum) + "%";
      cachedCond = doc["weather"]["condition_en"].as<String>();
    }
  }
  http.end();
}

// ===================== SETUP & MAIN LOOP ==============================
void setup() {
  Serial.begin(115200);
  pinMode(PIN_TOUCH, INPUT);
  pinMode(PIN_VIBRATE, OUTPUT);
  pinMode(PIN_IR_LIFT, INPUT);
  pinMode(PIN_FRONT_BTN, INPUT_PULLUP);

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  oled.begin();
  showScreenMessage("Puku Puku", "Sona!", 2500);
  renderOLED();

  mpu.begin();
  mpu.setAccelerometerRange(MPU6050_RANGE_4_G);

  audio.setPinout(PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DOUT);
  audio.setVolume(18);

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long startAttempt = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startAttempt < 7000) {
    delay(250);
  }
  if (WiFi.status() == WL_CONNECTED) {
    syncWeatherAndTime();
    speakBangla("হ্যালো সোনামণি! আমি তোমার পুকু পুকু সোনা!");
  }
  lastInteractMs = millis();
}

void loop() {
  audio.loop();
  unsigned long now = millis();

  // 1. Automatic Natural Blinking
  if (!isBlinking && now - lastBlinkMs > 3400) {
    isBlinking = true;
    lastBlinkMs = now;
  } else if (isBlinking && now - lastBlinkMs > 130) {
    isBlinking = false;
    lastBlinkMs = now;
  }

  // 2. Capacitive Head Touch (TTP223)
  static bool lastTouch = false;
  bool touched = digitalRead(PIN_TOUCH) == HIGH;
  if (touched && !lastTouch) {
    lastInteractMs = now;
    currentApp = APP_FACE;
    currentFace = FACE_SQUINT;
    moodScore = min(100, moodScore + 5);
    vibratePattern("purr");
    speakBangla("হিহি! মাথায় আদর করে দেওয়ার জন্য ধন্যবাদ সোনামণি!");
  }
  lastTouch = touched;

  // 3. Table Lift Detection (TCRT5000 Bottom IR)
  bool lifted = digitalRead(PIN_IR_LIFT) == HIGH;
  if (lifted && !wasLifted) {
    lastInteractMs = now;
    currentApp = APP_FACE;
    currentFace = FACE_SCARED;
    vibratePattern("double");
    speakBangla("আরে আরে! উপরে তুললে আমার ভয় লাগে তো!");
  } else if (!lifted && wasLifted) {
    currentFace = FACE_HAPPY;
  }
  wasLifted = lifted;

  // 4. MPU6050 Shake & Upside-Down Detection
  sensors_event_t a, g, temp;
  if (mpu.getEvent(&a, &g, &temp)) {
    float totalG = sqrt(a.acceleration.x * a.acceleration.x +
                        a.acceleration.y * a.acceleration.y +
                        a.acceleration.z * a.acceleration.z);
    if (totalG > 22.0) { // Hard Shake!
      lastInteractMs = now;
      if (currentApp == APP_DICE) {
        diceVal = random(1, 7);
        vibratePattern("double");
      } else {
        shakeCount++;
        currentFace = (shakeCount >= 3) ? FACE_SICK : FACE_DIZZY;
        vibratePattern("double");
        speakBangla(shakeCount >= 3
          ? "উফ! আর ঝাঁকি দিও না প্লিজ, আমার শরীর খারাপ লাগছে!"
          : "ওরে বাবা! আমার মাথা ঘুরছে তো!");
      }
      delay(350);
    }

    bool upsideDown = (a.acceleration.z < -7.5);
    if (upsideDown && !wasUpsideDown) {
      lastInteractMs = now;
      currentFace = FACE_UPSIDE_DOWN;
      speakBangla("এই! আমাকে উল্টো করে রাখলে কেন? সোজা করো প্লিজ!");
    } else if (!upsideDown && wasUpsideDown) {
      currentFace = FACE_HAPPY;
    }
    wasUpsideDown = upsideDown;
  }

  // 5. Front Bezel Pill Button (Cycle Mini-Apps)
  static bool lastBtn = HIGH;
  bool btn = digitalRead(PIN_FRONT_BTN);
  if (btn == LOW && lastBtn == HIGH) {
    lastInteractMs = now;
    currentApp = (AppMode)(((int)currentApp + 1) % 5);
    vibratePattern("short");
    delay(180);
  }
  lastBtn = btn;

  // 6. Idle & Neglect Behaviour
  unsigned long idleSec = (now - lastInteractMs) / 1000;
  if (currentApp == APP_FACE && idleSec == 180) {
    showScreenMessage("amake", "bhule gele?", 4000);
    speakBangla("এই সোনামণি, আমাকে কি ভুলেই গেলে? একটু কথা বলো না!");
    lastInteractMs = now - 181000UL;
  } else if (currentApp == APP_FACE && idleSec > 420) {
    currentFace = FACE_SLEEPING;
  }

  // 7. Periodic Weather Sync (every 5 min)
  if (now - lastWeatherSyncMs > 300000UL) {
    lastWeatherSyncMs = now;
    syncWeatherAndTime();
  }

  renderOLED();
  delay(35);
}
