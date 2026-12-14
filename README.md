# Radar Militar Sonar 180° — Arduino Uno + Servo SG90 + HC-SR04

Sistema de Radar / Sonar Tático em tempo real usando **Arduino Uno**, **Micro Servo SG90** e **Sensor Ultrassônico HC-SR04**, com interface visual CRT fosforescente no navegador (e modo terminal!), som de sonar sintetizado e **trava de mira ao clicar num alvo**.

## Demonstração em Execução Real

| Painel Sonar Tático 180° (`make radar`) | Montagem Física (Arduino Uno + HC-SR04 + SG90) |
| :---: | :---: |
| ![Painel Sonar Tático 180° rodando ao vivo](assets/radar-sonar-live.png) | <img src="assets/radar-hardware.jpg" alt="Montagem física do Arduino Uno com HC-SR04 e Servo SG90" width="420" /> |

## Esquema de Ligação (Direto no Uno — Sem precisar de Protoboard!)

1. **Desplugue o Uno da USB** e retire o LCD Keypad Shield de cima dele para liberar todos os conectores fêmea do Arduino Uno.
2. Prenda o sensor ultrassônico **`HC-SR04`** em cima da hélice do **`Servo SG90`** (com um elástico, fita dupla-face ou fita isolante), olhando para frente quando o servo estiver no meio (`90°`).
3. Faça estas **7 conexões** com jumpers:

### Micro Servo `SG90` (use 3 jumpers Macho–Macho no conector do servo)
| Fio do Servo | Pino no Arduino Uno | Função |
| :--- | :--- | :--- |
| **Vermelho** | **`5V`** | Alimentação 5V do motor |
| **Marrom** | **`GND`** | Terra |
| **Laranja** | **`9`** (`~9`) | Sinal PWM de ângulo |

### Sensor Ultrassônico `HC-SR04` (use 4 jumpers Macho–Fêmea nos pinos do sensor)
| Pino do HC-SR04 | Pino no Arduino Uno | Função |
| :--- | :--- | :--- |
| **`VCC`** | **`IOREF`** *(ou trilha `5V` na protoboard)* | No Uno R3, o pino `IOREF` (ao lado do `RESET`/`3.3V`) é ligado direto na linha **5V**! |
| **`Trig`** | **`11`** (`~11`) | Disparo do pulso ultrassônico |
| **`Echo`** | **`12`** | Retorno do eco |
| **`GND`** | **`GND`** *(o Uno tem 3 pinos `GND`!)* | Terra |

*(Opcional: Buzzer `+` no pino **`A1`** e `-` no terceiro pino **`GND`** para apito físico de proximidade).*

## Comandos Rápidos

```bash
make build      # Compila o firmware do radar
make upload     # Compila e grava no Arduino Uno conectado
make radar      # Abre o Radar Militar Gráfico no navegador (http://127.0.0.1:8765)
make radar-cli  # Abre o Radar Semicircular direto no terminal
make check      # Testa rapidamente a telemetria USB
```

## Recursos Táticos da Interface
- **Varredura 180° Fosforescente:** Rastro luminoso em tempo real com contorno persistente do ambiente e sombra de oclusão atrás dos obstáculos.
- **Trava de Mira com 1 Clique:** Clique em qualquer ponto do radar na tela para apontar e travar o servo físico exatamente naquele ângulo!
- **Varredura de Setor (`55°–125°`):** Concentra a velocidade do radar numa janela frontal estreita.
- **Áudio Sonar Web Audio API:** Liga o clássico *"PING"* de submarino e alarme acelerado quando alguém entra na zona vermelha configurável.
