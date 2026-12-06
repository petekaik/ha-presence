from collector import ah, resolves
# Bluetooth Core spec Vol 3 Part H 2.2.2 sample: IRK ec0234a357c8ad05341010a60a397d9b, prand 708194 -> hash 0dfbaa
k = bytes.fromhex("ec0234a357c8ad05341010a60a397d9b")
assert ah(k, bytes.fromhex("7081940dfbaa"))
assert resolves({"x": k}, "70:81:94:0D:FB:AA") == "x"
assert resolves({"x": k}, "70:81:94:0D:FB:AB") is None
assert resolves({"x": k}, "F0:81:94:0D:FB:AA") is None   # static address, never resolves
assert resolves({"x": k}, "f0e1d2c3b4a59687f0e1d2c3b4a59687_100_200") is None  # iBeacon key
print("ok")
