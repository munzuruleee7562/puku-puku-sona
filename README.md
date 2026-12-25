# পুকু পুকু সোনা (Puku Puku Sona) 🧡

মেহার (Meha) জন্য তৈরি কথা বলা ডেস্কটপ পেট রোবট, ইনস্টলযোগ্য মোবাইল ওয়েব অ্যাপ (PWA), Android APK এবং `ESP32-S3` / `ESP8266` স্মার্ট হোম কন্ট্রোলার।

## লাইভ লিংক
- **ওয়েব অ্যাপ (PWA):** https://puku-puku-sona.web.app
- **ডেস্কটপ ড্যাশবোর্ড:** https://puku-puku-sona.web.app/desktop
- **GitHub রিপোজিটরি:** https://github.com/munzuruleee7562/puku-puku-sona

## ডেভেলপমেন্ট ও আপডেট ওয়ার্কফ্লো
1. **সব পরিবর্তন ব্রাঞ্চে:** যেকোনো নতুন ফিচার বা বাগ-ফিক্স সরাসরি `main`-এ না করে আলাদা ব্রাঞ্চে (`feat/...` বা `fix/...`) করা হয়।
2. **আগে প্রিভিউ:** Android APK বিল্ড করার আগে **Firebase Preview Channel**-এ অ্যাপের প্রিভিউ দেখা হয়।
3. **কনফার্মেশনের পর মার্জ:** ইউজার কনফার্ম করলে Pull Request `main` ব্রাঞ্চে মার্জ হয়, `public/version.json`-এর ভার্সন বাড়ে এবং লাইভ ডিপ্লয়/রিলিজ হয়।
4. **অ্যাপের `🔄 আপডেট` বাটন:** অ্যাপ থেকে আপডেট বাটন চাপলে সরাসরি GitHub (`raw.githubusercontent.com/munzuruleee7562/puku-puku-sona/main/public/version.json`) থেকে সর্বশেষ ভার্সন চেক ও আপডেট করা যায়।

## ফোল্ডার কাঠামো
- `public/` — Firebase Hosting ও ইনস্টলযোগ্য Web App (PWA)
- `android/` — নেটিভ Android অ্যাপ সোর্স (`MainActivity.java`, `build_apk.sh`)
- `firmware/` — `ESP32-S3` রোবট এবং `ESP8266` স্মার্ট হোম রিলে কোড
- `server.py` — লোকাল Python বাংলা TTS ও স্মার্ট হোম ব্যাকএন্ড
- `HARDWARE_GUIDE_BN.md` — হার্ডওয়্যার ওয়্যারিং ও 3D প্রিন্টিং গাইড
