import network
import urequests
import time
import machine
import gc
from machine import Pin, SoftI2C, PWM
import ssd1306

# ==========================================
# 1. Wi-Fi & API Configuration
# ==========================================
SSID = "MyOptimum c68b29"
PASSWORD = "lavender-871-608"
API_KEY = "afd485cf-b3c9-43cf-9981-c49b53ebef5f"

BASE_URL = "https://api.balldontlie.io/nfl/v1/games?seasons[]=2026&weeks[]=9"

# --- STATIC IP CONFIGURATION ---
STATIC_IP = "192.168.1.150"
SUBNET    = "255.255.255.0"
GATEWAY   = "192.168.1.1"
DNS       = "8.8.8.8"

# Bulletproof Wi-Fi connection routine with State-Error Recovery & Static IP
wlan = network.WLAN(network.STA_IF)

def establish_wifi():
    try:
        if wlan.active():
            wlan.active(False)
            time.sleep(1)
        wlan.active(True)
        time.sleep(1)
        
        wlan.ifconfig((STATIC_IP, SUBNET, GATEWAY, DNS))
        
        try:
            wlan.config(pm=wlan.PM_NONE)
        except AttributeError:
            pass
            
        print("Connecting to Wi-Fi with Static IP...")
        wlan.connect(SSID, PASSWORD)
        
    except OSError as e:
        print("Caught Wi-Fi state error. Resetting radio driver...")
        wlan.active(False)
        time.sleep(2)
        wlan.active(True)
        time.sleep(1)
        wlan.ifconfig((STATIC_IP, SUBNET, GATEWAY, DNS))
        wlan.connect(SSID, PASSWORD)

    connected = False
    for i in range(15):
        if wlan.isconnected():
            connected = True
            break
        print(".", end="")
        time.sleep(0.5)
    print()
    return connected

if not establish_wifi():
    print("Initial connection failed. Rebooting board in 2 seconds...")
    time.sleep(2)
    machine.reset()
else:
    print("Connected successfully! Network Config:", wlan.ifconfig())

# ==========================================
# 2. ESP32-C3 Hardware Setup & Pin Mapping
# ==========================================
i2c = SoftI2C(scl=Pin(5), sda=Pin(4))
oled = ssd1306.SSD1306_I2C(128, 64, i2c)

# PWM Buzzer setup on GPIO 3
buzzer = PWM(Pin(3), freq=2000, duty_u16=0)

# Push Button on safe ESP32-C3 GPIO 1 (with internal pull-up)
button = Pin(1, Pin.IN, Pin.PULL_UP)

# ==========================================
# 3. Helper Functions
# ==========================================
def trigger_buzzer(duration=0.8, frequency=2000):
    buzzer.freq(frequency)
    buzzer.duty_u16(32768)
    time.sleep(duration)
    buzzer.duty_u16(0)

def fetch_games():
    # Ensure Wi-Fi is still actively connected before pinging the API
    if not wlan.isconnected():
        print("Wi-Fi connection lost. Reconnecting...")
        if not establish_wifi():
            return []

    response = None
    try:
        headers = {"Authorization": API_KEY}
        fresh_url = BASE_URL + "&_t=" + str(int(time.time()))
        
        gc.collect()
        
        response = urequests.get(fresh_url, headers=headers)
        if response.status_code == 200:
            payload = response.json()
            return payload.get("data", [])
    except Exception as e:
        print("API Request Error or Timeout:", e)
        # Force a quick pause to let network socket buffers clear on error
        time.sleep(2)
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        gc.collect()
    return []

def draw_game(game):
    home_obj = game.get("home_team", {})
    if isinstance(home_obj, dict):
        home_abbr = home_obj.get("abbreviation") or home_obj.get("name") or "HOM"
    else:
        home_abbr = str(home_obj) if home_obj else "HOM"

    visitor_obj = game.get("visitor_team") or game.get("away_team", {})
    if isinstance(visitor_obj, dict):
        away_abbr = visitor_obj.get("abbreviation") or visitor_obj.get("name") or "AWY"
    else:
        away_abbr = str(visitor_obj) if visitor_obj else "AWY"

    raw_h = game.get("home_team_score")
    raw_a = game.get("visitor_team_score") if game.get("visitor_team_score") is not None else game.get("away_team_score")
    h_score = raw_h if raw_h is not None else 0
    a_score = raw_a if raw_a is not None else 0
    
    status = game.get("status", "Upcoming")
    quarter = game.get("period") or game.get("quarter") or "0"
    clock = game.get("time", " ")

    oled.fill(0)
    oled.text(str(status) + " Q" + str(quarter), 0, 0)
    oled.text("Time: " + str(clock), 0, 12)
    oled.text(str(away_abbr) + ": " + str(a_score), 0, 30)
    oled.text(str(home_abbr) + ": " + str(h_score), 0, 42)
    oled.show()

# ==========================================
# 4. Main Scoreboard Loop
# ==========================================
def run_scoreboard():
    games = fetch_games()
    current_game_index = 0
    previous_scores = {}
    
    last_api_fetch = time.time()
    last_button_state = 1
    
    print("Starting ESP32-C3 NFL Scoreboard...")

    while True:
        current_time = time.time()

        if current_time - last_api_fetch > 60 or not games:
            new_games = fetch_games()
            if new_games:
                games = new_games
                
                for game in games:
                    game_id = game.get("id")
                    
                    raw_h = game.get("home_team_score")
                    raw_a = game.get("visitor_team_score") if game.get("visitor_team_score") is not None else game.get("away_team_score")
                    
                    h_score = raw_h if raw_h is not None else 0
                    a_score = raw_a if raw_a is not None else 0

                    if game_id in previous_scores:
                        prev_h = previous_scores[game_id]["home"]
                        prev_a = previous_scores[game_id]["away"]

                        if h_score > prev_h or a_score > prev_a:
                            points = (h_score - prev_h) if h_score > prev_h else (a_score - prev_a)
                            print("Score update detected! Sounding PWM buzzer...")
                            trigger_buzzer(1.2 if points >= 6 else 0.4, frequency=1500 if points >= 6 else 2000)

                            for idx, g in enumerate(games):
                                if g.get("id") == game_id:
                                    current_game_index = idx
                                    break

                    previous_scores[game_id] = {"home": h_score, "away": a_score}
            last_api_fetch = current_time

        if not games:
            oled.fill(0)
            oled.text("No Games Found", 10, 25)
            oled.show()
            time.sleep(5)
            continue

        draw_game(games[current_game_index])

        start_wait = time.time()
        while time.time() - start_wait < 3:
            current_button_state = button.value()
            
            if last_button_state == 1 and current_button_state == 0:
                current_game_index = (current_game_index + 1) % len(games)
                print("Button pressed! Switched to game index:", current_game_index)
                draw_game(games[current_game_index])
                time.sleep(0.3)
                
            last_button_state = current_button_state
            time.sleep(0.05)

run_scoreboard()