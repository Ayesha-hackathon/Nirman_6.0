"""
Regression Test Suite: Single Physical Node Architecture & Dynamic Plant Assignment
Runs live tests against running FastAPI backend on http://127.0.0.1:8000/api/v1.
Verifies:
1. Exactly ONE physical ESP32 device ('ESP32_PORTABLE_01') and THREE plant records.
2. Hardware metadata associated with assigned plant (no duplicate node cards).
3. Telemetry stored once for assigned plant; unassigned plants show no duplicate readings.
4. Dynamic reassignment: changing assignment routes subsequent telemetry to new plant
   without rewriting historical telemetry.
"""

import sys
import unittest
import requests

BASE_URL = "http://127.0.0.1:8000/api/v1"


class TestSingleNodeArchitecture(unittest.TestCase):

    def test_01_device_fleet_composition(self):
        """Test 1: Verify exactly 1 hardware node and 3 botanical plant stations."""
        res = requests.get(f"{BASE_URL}/devices", timeout=5)
        self.assertEqual(res.status_code, 200)
        devices = res.json()

        hw_devices = [d for d in devices if d.get("is_hardware") is True or d["device_id"] == "ESP32_PORTABLE_01"]
        plant_devices = [d for d in devices if d.get("is_hardware") is False and d["device_id"] != "ESP32_PORTABLE_01"]

        self.assertEqual(len(hw_devices), 1, "There must be exactly ONE physical hardware device.")
        self.assertEqual(hw_devices[0]["device_id"], "ESP32_PORTABLE_01")
        self.assertEqual(len(plant_devices), 3, "There must be exactly THREE botanical plant records.")

        plant_ids = {d["device_id"] for d in plant_devices}
        self.assertEqual(plant_ids, {"TULSI_01", "HIBISCUS_01", "MONEYPLANT_01"})

    def test_02_hardware_metadata_linkage(self):
        """Test 2: Verify assigned plant has hardware_node_id and unassigned plants have None."""
        # Ensure assigned to TULSI_01
        requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "TULSI_01"}, timeout=5)

        res = requests.get(f"{BASE_URL}/devices", timeout=5)
        self.assertEqual(res.status_code, 200)
        devices = {d["device_id"]: d for d in res.json()}

        self.assertEqual(devices["TULSI_01"]["hardware_node_id"], "ESP32_PORTABLE_01")
        self.assertIsNone(devices["HIBISCUS_01"]["hardware_node_id"])
        self.assertIsNone(devices["MONEYPLANT_01"]["hardware_node_id"])

    def test_03_telemetry_stored_once_for_assigned_plant(self):
        """Test 3: Telemetry posted from ESP32_PORTABLE_01 routes to assigned plant only."""
        requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "TULSI_01"}, timeout=5)

        payload = {
            "device_id": "ESP32_PORTABLE_01",
            "soil_moisture": 68.5,
            "ntc_adc": 520.0,
            "ntc_baseline_adc": 620.0,
            "ntc_delta_adc": -100.0,
            "thermal_trend": "WARMER",
            "ambient_temperature": 27.5,
            "humidity": 55.0,
            "light_intensity": 450.0,
            "is_simulated": False
        }
        post_res = requests.post(f"{BASE_URL}/telemetry", json=payload, timeout=5)
        self.assertEqual(post_res.status_code, 200)
        data = post_res.json()
        self.assertEqual(data["plant_id"], "TULSI_01")
        self.assertEqual(data["device_id"], "ESP32_PORTABLE_01")

        # Query Tulsi latest
        tulsi_res = requests.get(f"{BASE_URL}/telemetry/TULSI_01/latest", timeout=5)
        self.assertEqual(tulsi_res.status_code, 200)
        self.assertEqual(tulsi_res.json()["telemetry"]["soil_moisture_pct"], 68.5)

        # Query Hibiscus latest - must NOT contain Tulsi's packet
        hib_res = requests.get(f"{BASE_URL}/telemetry/HIBISCUS_01/latest", timeout=5)
        if hib_res.status_code == 200:
            self.assertNotEqual(hib_res.json()["telemetry"]["id"], data["telemetry_id"])

    def test_04_dynamic_reassignment_preserves_history(self):
        """Test 4: Reassigning ESP32_PORTABLE_01 to Hibiscus routes subsequent telemetry to Hibiscus."""
        # 1. Capture latest Tulsi telemetry ID
        tulsi_res_before = requests.get(f"{BASE_URL}/telemetry/TULSI_01/latest", timeout=5)
        tulsi_id_before = tulsi_res_before.json()["telemetry"]["id"]

        # 2. Reassign to HIBISCUS_01
        assign_res = requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "HIBISCUS_01"}, timeout=5)
        self.assertEqual(assign_res.status_code, 200)
        self.assertEqual(assign_res.json()["assigned_plant_id"], "HIBISCUS_01")

        # 3. Check /devices reflects reassignment
        devs_res = requests.get(f"{BASE_URL}/devices", timeout=5)
        devs = {d["device_id"]: d for d in devs_res.json()}
        self.assertEqual(devs["HIBISCUS_01"]["hardware_node_id"], "ESP32_PORTABLE_01")
        self.assertIsNone(devs["TULSI_01"]["hardware_node_id"])

        # 4. Transmit new telemetry from ESP32_PORTABLE_01
        hib_payload = {
            "device_id": "ESP32_PORTABLE_01",
            "soil_moisture": 42.0,
            "ntc_adc": 610.0,
            "ntc_baseline_adc": 620.0,
            "ntc_delta_adc": -10.0,
            "thermal_trend": "STABLE",
            "ambient_temperature": 29.0,
            "humidity": 48.0,
            "light_intensity": 800.0,
            "is_simulated": False
        }
        post_res = requests.post(f"{BASE_URL}/telemetry", json=hib_payload, timeout=5)
        self.assertEqual(post_res.status_code, 200)
        new_data = post_res.json()
        self.assertEqual(new_data["plant_id"], "HIBISCUS_01")

        # 5. Verify Hibiscus latest returns new packet
        hib_latest = requests.get(f"{BASE_URL}/telemetry/HIBISCUS_01/latest", timeout=5)
        self.assertEqual(hib_latest.status_code, 200)
        self.assertEqual(hib_latest.json()["telemetry"]["soil_moisture_pct"], 42.0)

        # 6. Verify Tulsi history was NOT modified
        tulsi_res_after = requests.get(f"{BASE_URL}/telemetry/TULSI_01/latest", timeout=5)
        self.assertEqual(tulsi_res_after.status_code, 200)
        self.assertEqual(tulsi_res_after.json()["telemetry"]["id"], tulsi_id_before)

        # 7. Restore assignment back to TULSI_01 for production continuity
        restore_res = requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "TULSI_01"}, timeout=5)
        self.assertEqual(restore_res.status_code, 200)
        self.assertEqual(restore_res.json()["assigned_plant_id"], "TULSI_01")

    def test_05_assign_moneyplant_and_verify_telemetry(self):
        """Test 5: Assign Money Plant; GET assignment returns MONEYPLANT_01; packet stores under MONEYPLANT_01."""
        # 1. Assign to MONEYPLANT_01
        assign_res = requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "MONEYPLANT_01"}, timeout=5)
        self.assertEqual(assign_res.status_code, 200)
        self.assertEqual(assign_res.json()["assigned_plant_id"], "MONEYPLANT_01")

        # 2. Verify GET assignment returns MONEYPLANT_01 immediately
        get_res = requests.get(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assignment", timeout=5)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["assigned_plant_id"], "MONEYPLANT_01")

        # 3. Post telemetry with exact plant_id = MONEYPLANT_01
        payload = {
            "device_id": "ESP32_PORTABLE_01",
            "plant_id": "MONEYPLANT_01",
            "soil_moisture": 84.5,
            "ntc_adc": 640.0,
            "ntc_baseline_adc": 620.0,
            "ntc_delta_adc": 20.0,
            "thermal_trend": "COOLER",
            "ambient_temperature": 26.5,
            "humidity": 60.0,
            "light_intensity": 110.0,
            "is_simulated": False
        }
        post_res = requests.post(f"{BASE_URL}/telemetry", json=payload, timeout=5)
        self.assertEqual(post_res.status_code, 200)
        data = post_res.json()
        self.assertEqual(data["plant_id"], "MONEYPLANT_01")

        # 4. Verify Money Plant latest returns the packet
        money_latest = requests.get(f"{BASE_URL}/telemetry/MONEYPLANT_01/latest", timeout=5)
        self.assertEqual(money_latest.status_code, 200)
        self.assertEqual(money_latest.json()["telemetry"]["plant_id"], "MONEYPLANT_01")
        self.assertEqual(money_latest.json()["telemetry"]["soil_moisture_pct"], 84.5)

        # 5. Restore back to Tulsi
        requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "TULSI_01"}, timeout=5)

    def test_06_failed_assignment_rejected_and_retains_active_plant(self):
        """Test 6: Invalid assignment rejected with 400 and does NOT silently alter active plant."""
        # Active is TULSI_01
        bad_res = requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "CACTUS_01"}, timeout=5)
        self.assertEqual(bad_res.status_code, 400)
        self.assertIn("Invalid plant_id", bad_res.json()["detail"])

        # Verify assignment was retained
        get_res = requests.get(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assignment", timeout=5)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["assigned_plant_id"], "TULSI_01")

    def test_07_submitted_plant_id_preserved_without_tulsi_overwrite(self):
        """Test 7: Ingested telemetry respects packet plant_id and is never overwritten with TULSI_01."""
        payload = {
            "device_id": "ESP32_PORTABLE_01",
            "plant_id": "HIBISCUS_01",
            "soil_moisture": 55.0,
            "ntc_adc": 612.0,
            "ntc_baseline_adc": 620.0,
            "ntc_delta_adc": -8.0,
            "thermal_trend": "STABLE",
            "ambient_temperature": 27.8,
            "humidity": 51.0,
            "light_intensity": 350.0,
            "is_simulated": False
        }
        res = requests.post(f"{BASE_URL}/telemetry", json=payload, timeout=5)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["plant_id"], "HIBISCUS_01", "Packet plant_id must be strictly preserved.")

        # Clean up assignment back to TULSI_01
        requests.post(f"{BASE_URL}/devices/ESP32_PORTABLE_01/assign", json={"plant_id": "TULSI_01"}, timeout=5)


if __name__ == "__main__":
    unittest.main()
