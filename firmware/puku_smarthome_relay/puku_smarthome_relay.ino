/*
 * "পুকু পুকু সোনা" — Smart Home Wi-Fi Relay Controller (ESP8266 NodeMCU)
 * ------------------------------------------------------------------------
 * এই কোডটি বাসার সুইচবোর্ডের ভেতরে থাকা ESP8266 NodeMCU + 4/5-Channel Relay
 * মডিউলে আপলোড করলে "পুকু পুকু সোনা" ভয়েস কমান্ডের সাথে সাথে ঘরের লাইট ও ফ্যান
 * অন/অফ করবে।
 *
 * Relay Pin Mapping (Active LOW Opto-Isolated Relay Module):
 *   - D1 (GPIO 5)  -> বেডরুমের লাইট (bedroom_light)
 *   - D2 (GPIO 4)  -> বেডরুমের ফ্যান  (bedroom_fan)
 *   - D5 (GPIO 14) -> রান্নাঘরের লাইট (kitchen_light)
 *   - D6 (GPIO 12) -> ডাইনিংয়ের ফ্যান  (dining_fan)
 *   - D7 (GPIO 13) -> ডাইনিংয়ের লাইট (dining_light)
 */

#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <ArduinoJson.h>

const char* WIFI_SSID   = "YOUR_HOME_WIFI_SSID";
const char* WIFI_PASS   = "YOUR_HOME_WIFI_PASSWORD";
const char* POLL_URL    = "http://192.168.0.100:8765/api/smarthome/esp_poll";

// Standard 4-channel relay boards are Active-LOW (LOW = Relay ON, HIGH = Relay OFF)
#define RELAY_ACTIVE_LOW true

#define PIN_BEDROOM_LIGHT  5   // D1
#define PIN_BEDROOM_FAN    4   // D2
#define PIN_KITCHEN_LIGHT  14  // D5
#define PIN_DINING_FAN     12  // D6
#define PIN_DINING_LIGHT   13  // D7

void writeRelay(uint8_t pin, bool turnOn) {
  if (RELAY_ACTIVE_LOW) {
    digitalWrite(pin, turnOn ? LOW : HIGH);
  } else {
    digitalWrite(pin, turnOn ? HIGH : LOW);
  }
}

void setup() {
  Serial.begin(115200);

  uint8_t pins[] = {
    PIN_BEDROOM_LIGHT, PIN_BEDROOM_FAN,
    PIN_KITCHEN_LIGHT, PIN_DINING_FAN, PIN_DINING_LIGHT
  };
  for (uint8_t p : pins) {
    pinMode(p, OUTPUT);
    writeRelay(p, false); // Safe boot: all OFF initially
  }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(400);
    Serial.print(".");
  }
  Serial.println("\nConnected! Smart Home Relay Node Ready.");
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    WiFiClient client;
    HTTPClient http;
    if (http.begin(client, POLL_URL)) {
      int code = http.GET();
      if (code == 200) {
        JsonDocument doc;
        if (!deserializeJson(doc, http.getString())) {
          writeRelay(PIN_BEDROOM_LIGHT, doc["bedroom_light"] == 1);
          writeRelay(PIN_BEDROOM_FAN,   doc["bedroom_fan"]   == 1);
          writeRelay(PIN_KITCHEN_LIGHT, doc["kitchen_light"] == 1);
          writeRelay(PIN_DINING_FAN,    doc["dining_fan"]    == 1);
          writeRelay(PIN_DINING_LIGHT,  doc["dining_light"]  == 1);
        }
      }
      http.end();
    }
  }
  delay(600); // Fast 0.6s response time
}
