"""
Battery monitoring for the Waveshare UPS HAT (C): an INA219 power monitor on
I2C bus 1, address 0x43, sitting between the battery and the HAT's boost
converter.

Only two registers are read, and nothing is ever written to the chip:
- Bus voltage: the battery voltage (under load), 4 mV per bit, independent of
  the calibration register, so it's valid with the chip's power-on defaults.
- Shunt voltage: signed, 10 uV per bit; also calibration-independent. Its sign
  says which way current flows through the shunt - positive means the battery
  is being charged (matches the positive current_ma rows logged while the
  charger was still plugged in, see ~/batterytest on the Pi).

Voltage is converted to a percentage via a discharge curve rather than the
Waveshare demo's linear 3.0-4.2 V mapping: a Li-ion cell spends most of its
capacity on a fairly flat 3.7-3.9 V plateau and then drops off a cliff, so a
linear mapping sits at 60-75% most of the night and then hits 0 within a few
minutes - useless as a shutdown threshold.
"""

import statistics
from collections import deque

from smbus2 import SMBus


class BatteryMonitor:
    """Samples battery voltage/charging state and derives a smoothed percentage."""

    I2C_BUS = 1
    I2C_ADDRESS = 0x43
    _REG_SHUNT_VOLTAGE = 0x01
    _REG_BUS_VOLTAGE = 0x02

    # Median over the last N samples, so short voltage sags from Bluetooth/WiFi
    # bursts (visible as ~30 mV dips in the discharge logs) neither make the
    # percentage flicker nor trip the low-battery shutdown on their own.
    SMOOTHING_SAMPLES = 6
    # Samples needed before the low-battery check is trusted at all.
    MIN_SAMPLES_FOR_SHUTDOWN = 3

    # Shunt voltage above this means the battery is charging (~50 mA on a
    # 0.01 ohm shunt) - comfortably above noise, far below a real charge current.
    CHARGING_SHUNT_MV = 0.5

    # Shut down gracefully at or below this percentage (see DISCHARGE_CURVE):
    # ~3.46 V under load. A discharge run during Bluetooth playback reached
    # 3.52 V (shown as 5%) after 2h11m without hitting the steep end of the
    # curve, so this still leaves a margin before the cell drops off.
    SHUTDOWN_AT_PERCENT = 4

    # (voltage under load, percent), descending. A typical single-cell LiPo
    # curve (1000 mAh), shifted down for the Pi's ~0.3 A playback load (the
    # cell read ~4.04 V right after unplugging a full charge). Roughly
    # consistent with a measured discharge during Bluetooth playback: 720 mAh
    # drawn going from 3.97 V to 3.52 V at a steady ~1.2 W.
    DISCHARGE_CURVE = [
        (4.05, 100),
        (3.97, 90),
        (3.90, 80),
        (3.84, 70),
        (3.79, 60),
        (3.75, 50),
        (3.72, 40),
        (3.69, 30),
        (3.65, 20),
        (3.60, 10),
        (3.50, 5),
        (3.30, 0),
    ]

    def __init__(self):
        self._bus = None
        self._voltages = deque(maxlen=self.SMOOTHING_SAMPLES)
        self.percent = None  # None while the HAT can't be read (e.g. not attached)
        self.charging = False

    def sample(self):
        """
        Take one reading and update `percent`/`charging`.

        Returns:
            True if the displayed percentage changed (including to/from unknown)
        """
        previous = self.percent
        try:
            if self._bus is None:
                self._bus = SMBus(self.I2C_BUS)
            voltage = (self._read_register(self._REG_BUS_VOLTAGE) >> 3) * 0.004
            shunt_raw = self._read_register(self._REG_SHUNT_VOLTAGE)
        except OSError as e:
            if previous is not None or self._bus is not None:
                print(f"Battery read failed: {e}")
            self._close_bus()
            self._voltages.clear()
            self.percent = None
            self.charging = False
            return previous is not None

        shunt_mv = (shunt_raw - 0x10000 if shunt_raw & 0x8000 else shunt_raw) * 0.01
        self.charging = shunt_mv > self.CHARGING_SHUNT_MV
        self._voltages.append(voltage)
        self.percent = self._voltage_to_percent(statistics.median(self._voltages))
        return self.percent != previous

    def is_critically_low(self):
        """Whether the battery is low enough that the Pi should shut down now.
        Never true while charging, or before enough samples have been taken."""
        return (
            self.percent is not None
            and not self.charging
            and len(self._voltages) >= self.MIN_SAMPLES_FOR_SHUTDOWN
            and self.percent <= self.SHUTDOWN_AT_PERCENT
        )

    def close(self):
        self._close_bus()

    def _read_register(self, register):
        data = self._bus.read_i2c_block_data(self.I2C_ADDRESS, register, 2)
        return (data[0] << 8) | data[1]

    def _close_bus(self):
        if self._bus is not None:
            try:
                self._bus.close()
            except OSError:
                pass
            self._bus = None

    @classmethod
    def _voltage_to_percent(cls, voltage):
        """Linear interpolation between DISCHARGE_CURVE points, clamped to 0-100."""
        curve = cls.DISCHARGE_CURVE
        if voltage >= curve[0][0]:
            return curve[0][1]
        for (v_high, p_high), (v_low, p_low) in zip(curve, curve[1:]):
            if voltage >= v_low:
                fraction = (voltage - v_low) / (v_high - v_low)
                return round(p_low + fraction * (p_high - p_low))
        return curve[-1][1]
