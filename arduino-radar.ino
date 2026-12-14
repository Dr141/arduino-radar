/*
 * RADAR MILITAR SONAR 180° - Arduino Uno + Servo SG90 + Ultrassonico HC-SR04
 *
 * Ligações (direto no Arduino Uno - retire o LCD Shield para liberar os pinos):
 *   Servo Motor SG90:
 *     - Fio Vermelho (VCC) -> Pino 5V do Uno
 *     - Fio Marrom   (GND) -> Pino GND do Uno
 *     - Fio Laranja  (PWM) -> Pino D9 do Uno
 *
 *   Sensor Ultrassonico HC-SR04:
 *     - VCC  -> Pino IOREF do Uno (no Uno R3 eh ligado direto na trilha 5V!)
 *               [ou ligue junto no 5V usando uma protoboard]
 *     - Trig -> Pino D11 do Uno
 *     - Echo -> Pino D12 do Uno
 *     - GND  -> Outro pino GND do Uno (o Uno possui 3 pinos GND!)
 *
 *   Opcional (Alarme Sonoro no Hardware):
 *     - Buzzer (+) -> Pino A1  |  Buzzer (-) -> Terceiro pino GND do Uno
 *
 * Comandos aceitos via USB Serial (115200 baud):
 *   - AUTO              : Varredura automatica continua
 *   - PAUSE             : Pausa no angulo atual mantendo leitura ao vivo
 *   - ANGLE <5..175>    : Mira manual / Trava de alvo em um angulo especifico
 *   - SECTOR <min> <max>: Define setor de varredura (ex: SECTOR 55 125 ou SECTOR 10 170)
 *   - SPEED <12..90>    : Intervalo em ms por passo do servo (menor = mais rapido)
 *   - ALERT <10..250>   : Distancia de alerta de intruso em cm
 *   - BEEP <0|1>        : Liga/desliga bip no pino A1 quando em alerta
 */

#include <Servo.h>

const uint8_t PIN_SERVO  = 9;
const uint8_t PIN_TRIG   = 11;
const uint8_t PIN_ECHO   = 12;
const uint8_t PIN_LED    = LED_BUILTIN; // Pino 13
const uint8_t PIN_BUZZER = A1;          // Buzzer opcional

// Timeout de 22.000 us (~377 cm max) evita travar o servo em espaco aberto
const unsigned long ECHO_TIMEOUT_US = 22000UL;

enum ScanMode : uint8_t {
  MODE_AUTO   = 0,
  MODE_LOCK   = 1
};

Servo radarServo;

ScanMode scanMode = MODE_AUTO;
int currentAngle  = 90;
int sweepDir      = 1;     // +1 ou -1
int sweepStepDeg  = 2;     // Passo de 2 graus p/ varredura fluida e rapida
int minAngle      = 10;    // Evita fim de curso mecanico do SG90 (protege 5V USB)
int maxAngle      = 170;

uint16_t stepDelayMs = 28; // Tempo de acomodacao do servo por passo
uint16_t alertDistCm = 35; // Zona vermelha de alerta (cm)
bool hwBeepEnabled   = true;

unsigned long lastStepMs = 0;
unsigned long lastBeepMs = 0;
char cmdBuf[48];
uint8_t cmdLen = 0;

// Mede a distancia em centimetros (-1.0 se fora de alcance)
float measureDistanceCm() {
  digitalWrite(PIN_TRIG, LOW);
  delayMicroseconds(3);
  digitalWrite(PIN_TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_TRIG, LOW);

  unsigned long durationUs = pulseIn(PIN_ECHO, HIGH, ECHO_TIMEOUT_US);
  if (durationUs == 0) {
    return -1.0f; // Sem eco dentro do alcance (~375 cm)
  }

  float cm = (durationUs * 0.0343f) * 0.5f;
  if (cm < 1.5f || cm > 360.0f) {
    return -1.0f;
  }
  return cm;
}

// Em modo trava de mira, tira a menor/mediana simples de 2 leituras rapidas
float readFilteredDistanceCm() {
  float d1 = measureDistanceCm();
  if (scanMode != MODE_LOCK) {
    return d1;
  }
  delay(8);
  float d2 = measureDistanceCm();
  if (d1 < 0) return d2;
  if (d2 < 0) return d1;
  return (d1 + d2) * 0.5f;
}

void emitTelemetry(float distCm) {
  bool inAlert = (distCm > 0.0f && distCm <= (float)alertDistCm);
  digitalWrite(PIN_LED, inAlert ? HIGH : LOW);

  if (inAlert && hwBeepEnabled) {
    unsigned long now = millis();
    // Bip proporcional a proximidade do alvo
    unsigned long interval = (unsigned long)constrain((int)(distCm * 9.0f), 90, 450);
    if (now - lastBeepMs >= interval) {
      lastBeepMs = now;
      tone(PIN_BUZZER, 1450, 25);
    }
  }

  Serial.print(F("@RADAR angle="));
  Serial.print(currentAngle);
  Serial.print(F(" dist="));
  Serial.print(distCm, 1);
  Serial.print(F(" min="));
  Serial.print(minAngle);
  Serial.print(F(" max="));
  Serial.print(maxAngle);
  Serial.print(F(" dir="));
  Serial.print(sweepDir);
  Serial.print(F(" mode="));
  Serial.print(scanMode == MODE_AUTO ? F("AUTO") : F("LOCK"));
  Serial.print(F(" alert="));
  Serial.print(alertDistCm);
  Serial.print(F(" speed="));
  Serial.println(stepDelayMs);
}

void processCommand(char* line) {
  // Remove espacos iniciais
  while (*line == ' ') line++;
  if (*line == '\0') return;

  if (strncmp(line, "AUTO", 4) == 0) {
    scanMode = MODE_AUTO;
  } else if (strncmp(line, "PAUSE", 5) == 0) {
    scanMode = MODE_LOCK;
  } else if (strncmp(line, "ANGLE ", 6) == 0) {
    int target = atoi(line + 6);
    target = constrain(target, 5, 175);
    scanMode = MODE_LOCK;
    currentAngle = target;
    radarServo.write(currentAngle);
  } else if (strncmp(line, "SECTOR ", 7) == 0) {
    int a = 10, b = 170;
    if (sscanf(line + 7, "%d %d", &a, &b) == 2) {
      a = constrain(a, 5, 170);
      b = constrain(b, a + 10, 175);
      minAngle = a;
      maxAngle = b;
      if (currentAngle < minAngle) currentAngle = minAngle;
      if (currentAngle > maxAngle) currentAngle = maxAngle;
      scanMode = MODE_AUTO;
    }
  } else if (strncmp(line, "SPEED ", 6) == 0) {
    int ms = atoi(line + 6);
    stepDelayMs = (uint16_t)constrain(ms, 12, 100);
  } else if (strncmp(line, "ALERT ", 6) == 0) {
    int cm = atoi(line + 6);
    alertDistCm = (uint16_t)constrain(cm, 10, 300);
  } else if (strncmp(line, "BEEP ", 5) == 0) {
    hwBeepEnabled = (atoi(line + 5) != 0);
    if (!hwBeepEnabled) noTone(PIN_BUZZER);
  }
}

void pollSerialCommands() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (cmdLen > 0) {
        cmdBuf[cmdLen] = '\0';
        processCommand(cmdBuf);
        cmdLen = 0;
      }
    } else if (cmdLen < sizeof(cmdBuf) - 1) {
      if (c >= 'a' && c <= 'z') c = c - 'a' + 'A';
      cmdBuf[cmdLen++] = c;
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TRIG, OUTPUT);
  digitalWrite(PIN_TRIG, LOW);
  pinMode(PIN_ECHO, INPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);

  radarServo.attach(PIN_SERVO);
  radarServo.write(currentAngle);
  delay(250);

  Serial.println(F("@INFO RADAR MILITAR 180 PRONTO"));
}

void loop() {
  pollSerialCommands();

  unsigned long now = millis();
  uint16_t interval = (scanMode == MODE_LOCK) ? 45 : stepDelayMs;

  if ((now - lastStepMs) >= interval) {
    lastStepMs = now;

    if (scanMode == MODE_AUTO) {
      currentAngle += sweepDir * sweepStepDeg;
      if (currentAngle >= maxAngle) {
        currentAngle = maxAngle;
        sweepDir = -1;
      } else if (currentAngle <= minAngle) {
        currentAngle = minAngle;
        sweepDir = 1;
      }
      radarServo.write(currentAngle);
      // Breve pausa para estabilizar o angulo antes do pulso ultrassonico
      delay(12);
    }

    float distCm = readFilteredDistanceCm();
    emitTelemetry(distCm);
  }
}
