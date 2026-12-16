def is_total_valid(invoice):
    return invoice["subtotal"] + invoice["tax"] == invoice["total"]


if __name__ == "__main__":
    cases = [
        ({"subtotal": 1000, "tax": 160, "total": 1160}, True),
        ({"subtotal": 1000, "tax": 160, "total": 1200}, False),
        ({"subtotal": 500, "tax": 0, "total": 500}, True),
    ]
    for invoice, expected in cases:
        result = is_total_valid(invoice)
        status = "OK  " if result is expected else "FAIL"
        print(f"{status} {invoice} -> got {result}, expected {expected}")
