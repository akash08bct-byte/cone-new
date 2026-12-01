import random

# =========================================================
# PLC SIMULATION MODE
# =========================================================

values = [0, 1, 0, 0, 0, 0, 0, 0, 0, 0]

data = 0
value = 0

# Simulated PLC register storage
registers = {
    400: 1,  # Machine status
    420: 0,  # White light result
    422: 0,  # UV result
    470: 0,  # Reset
    450: 0,  # Mode
    468: 0,  # Sensor count
}


# =========================================================
# CONNECTION
# =========================================================

def ensure_connected():
    return True


# =========================================================
# WHITE LIGHT SIGNAL
# =========================================================

def white_light_signal():
    global data, value

    value = random.choice(values)

    # print("White Light PLC:", value)

    # Detect White Light ON only once
    if value == 1 and data == 0:
        data = 1
        print("White Light ON - Capture White Image")
        return 1

    return 0


# =========================================================
# UV SIGNAL
# =========================================================

def uv_light_signal():
    global data, value

    # Detect White Light OFF after it was ON
    if data == 1 and value == 0:
        data = 0

        print("White Light OFF - UV stage ready")
        print("Capture UV Image")

        return 1

    return 0


# =========================================================
# READ REGISTER
# =========================================================

def read_register(address):
    try:
        if not ensure_connected():
            return None

        value = registers.get(address, 0)

        print(f"[SIM PLC READ] Address={address}, Value={value}")

        return value

    except Exception as e:
        print(f"[PLC READ EXCEPTION] Address={address}, Error={e}")
        return None


# =========================================================
# WRITE REGISTER
# =========================================================

def write_register(address, value):
    try:
        if not ensure_connected():
            print("PLC not connected")
            return False

        registers[address] = int(value)

        print(f"[SIM PLC WRITE] Address={address}, Value={value}")

        return True

    except Exception as e:
        print(
            f"[PLC WRITE EXCEPTION] "
            f"Address={address}, Value={value}, Error={e}"
        )

        return False


# =========================================================
# MACHINE STATUS
# =========================================================

def machine_status():
    value = read_register(400)

    if value is None:
        print("Machine/PLC not connected")
        return False

    print(f"Machine connected, status={value}")
    return value


# =========================================================
# MACHINE RESET
# =========================================================

def machine_reset():
    return write_register(470, 1)


# =========================================================
# WHITE RESULT
# =========================================================

def white_light_result(result):
    try:
        return write_register(420, result)

    except Exception as e:
        print(f"White light result write failed: {e}")
        return False


# =========================================================
# UV RESULT
# =========================================================

def uv_light_result(result):
    try:
        return write_register(422, result)

    except Exception as e:
        print(f"UV light result write failed: {e}")
        return False


# =========================================================
# MODE
# =========================================================

def check_mode():
    return read_register(450)


# =========================================================
# SENSOR COUNT
# =========================================================

def count_sensor():
    return read_register(468)


# =========================================================
# RESET SIMULATION
# =========================================================

def reset_simulation():
    global data, value

    data = 0
    value = 0

    registers[420] = 0
    registers[422] = 0

    print("Simulation reset")


# =========================================================
# TEST
# =========================================================

if __name__ == "__main__":

    for i in range(20):

        print(f"\n========== LOOP {i + 1} ==========")

        white = white_light_signal()

        if white:
            print("CAPTURE WHITE LIGHT IMAGE")

        uv = uv_light_signal()

        if uv:
            print("CAPTURE UV LIGHT IMAGE")