// Sensa: ESP32 Dev Module + MPU6050/MPU6500 + DS18B20.
// MPU6050: SDA GPIO21, SCL GPIO22. DS18B20: DQ GPIO4, pull-up ke 3V3.
// Serial 115200: ACC,x,y,z dalam g dan TEMP,suhu dalam derajat Celsius.
#include <Arduino.h>
#include <Wire.h>
#include <OneWire.h>
#include <DallasTemperature.h>

constexpr int PIN_SDA = 21;
constexpr int PIN_SCL = 22;
constexpr int PIN_DQ = 4;
constexpr uint8_t REG_WHO_AM_I = 0x75;
constexpr uint8_t ID_MPU6050 = 0x68;
constexpr uint8_t ID_MPU6500 = 0x70;
constexpr uint8_t REG_POWER = 0x6B;
constexpr uint8_t REG_ACCEL_CONFIG = 0x1C;
constexpr uint8_t REG_ACCEL_X_HIGH = 0x3B;
constexpr float COUNTS_PER_G = 16384.0f;

constexpr uint32_t ACC_INTERVAL_MS = 40;
constexpr uint32_t RETRY_INTERVAL_MS = 1500;
constexpr uint32_t TEMP_INTERVAL_MS = 1000;
// Waktu konversi maksimum DS18B20 pada resolusi 12 bit adalah 750 ms.
constexpr uint32_t TEMP_CONVERSION_MS = 800;

OneWire oneWire(PIN_DQ);
DallasTemperature probe(&oneWire);
DeviceAddress probeAddress;

bool i2cReady = false;
uint8_t mpuAddress = 0;
uint32_t lastMpuAction = 0;

bool probeReady = false;
bool conversionPending = false;
uint32_t lastProbeSearch = 0;
uint32_t conversionStarted = 0;

uint8_t writeRegister(uint8_t address, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission();
}

bool readRegisters(uint8_t address, uint8_t reg, uint8_t* bytes, size_t length) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(address, length) != length) return false;

  for (size_t index = 0; index < length; ++index) {
    bytes[index] = static_cast<uint8_t>(Wire.read());
  }
  return true;
}

uint8_t findMpu() {
  const uint8_t addresses[] = {0x68, 0x69};

  for (uint8_t address : addresses) {
    Serial.printf("DIAG MPU 0x%02X: ", address);

    Wire.beginTransmission(address);
    const uint8_t addressStatus = Wire.endTransmission();
    if (addressStatus != 0) {
      Serial.printf("alamat tidak merespons (kode I2C %u)\n", addressStatus);
      continue;
    }

    Serial.print("alamat merespons; ");
    uint8_t identity = 0;
    if (!readRegisters(address, REG_WHO_AM_I, &identity, 1)) {
      Serial.println("gagal baca WHO_AM_I");
      continue;
    }

    Serial.printf("ID=0x%02X; ", identity);
    if (identity != ID_MPU6050 && identity != ID_MPU6500) {
      Serial.println("ID tidak didukung");
      continue;
    }

    const uint8_t powerStatus = writeRegister(address, REG_POWER, 0x01);
    if (powerStatus != 0) {
      Serial.printf("gagal tulis REG_POWER (kode I2C %u)\n", powerStatus);
      continue;
    }

    const uint8_t configStatus = writeRegister(address, REG_ACCEL_CONFIG, 0x00);
    if (configStatus != 0) {
      Serial.printf("gagal tulis REG_ACCEL_CONFIG (kode I2C %u)\n", configStatus);
      continue;
    }

    Serial.println("konfigurasi OK");
    return address;
  }

  return 0;
}

float accelerationG(const uint8_t* bytes) {
  int32_t raw = (uint16_t(bytes[0]) << 8) | bytes[1];
  if (raw >= 32768) raw -= 65536;
  return raw / COUNTS_PER_G;
}

void updateAcceleration(uint32_t now) {
  if (!i2cReady) return;
  const uint32_t interval = mpuAddress ? ACC_INTERVAL_MS : RETRY_INTERVAL_MS;
  if (now - lastMpuAction < interval) return;

  lastMpuAction = now;
  if (!mpuAddress) {
    mpuAddress = findMpu();
    if (!mpuAddress) Serial.println("! MPU6050 belum terbaca. Cek SDA, SCL, dan header.");
    return;
  }

  uint8_t data[6];
  if (!readRegisters(mpuAddress, REG_ACCEL_X_HIGH, data, sizeof(data))) {
    mpuAddress = 0;
    Serial.println("! Koneksi MPU6050 terputus. Mencoba lagi.");
    return;
  }

  Serial.printf("ACC,%.4f,%.4f,%.4f\n",
                accelerationG(data), accelerationG(data + 2), accelerationG(data + 4));
}

void updateTemperature(uint32_t now) {
  if (!probeReady) {
    if (now - lastProbeSearch < RETRY_INTERVAL_MS) return;
    lastProbeSearch = now;
    probe.begin();
    probe.setWaitForConversion(false);
    probeReady = probe.getAddress(probeAddress, 0) && probeAddress[0] == 0x28;
    if (!probeReady) {
      Serial.println("! DS18B20 belum terbaca. Cek DATA, GND, 3V3, dan pull-up.");
      return;
    }
    conversionStarted = now - TEMP_INTERVAL_MS;
  }

  if (!conversionPending) {
    if (now - conversionStarted < TEMP_INTERVAL_MS) return;
    probe.requestTemperatures();
    conversionStarted = millis();
    conversionPending = true;
    return;
  }

  if (now - conversionStarted < TEMP_CONVERSION_MS) return;
  conversionPending = false;
  const float celsius = probe.getTempC(probeAddress);
  if (!(celsius >= -55.0f && celsius <= 125.0f)) {
    probeReady = false;
    lastProbeSearch = now;
    Serial.println("! Koneksi DS18B20 terputus atau data tidak valid. Mencoba lagi.");
    return;
  }
  Serial.printf("TEMP,%.2f\n", celsius);
}

void setup() {
  Serial.begin(115200);
  Serial.println("! Sensa ESP32 - diagnostik alamat I2C dan ID");
  i2cReady = Wire.begin(PIN_SDA, PIN_SCL, 100000);
  if (!i2cReady) Serial.println("! Gagal memulai I2C pada GPIO21 dan GPIO22.");
  const uint32_t now = millis();
  lastMpuAction = now - RETRY_INTERVAL_MS;
  lastProbeSearch = now - RETRY_INTERVAL_MS;
}

void loop() {
  updateAcceleration(millis());
  updateTemperature(millis());
  delay(1);
}
