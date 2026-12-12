import re

# Exact response from the API
text = """Dr. Atharva Jadhav (Skin Specialist) has these slots tomorrow, 3 December:
                1. 9:00 AM – 9:30 AM
                2. 10:30 AM – 11:00 AM
                3. 11:00 AM – 11:30 AM
                4. 11:30 AM – 12:00 PM
                5. 12:00 PM – 12:30 PM
                6. 12:30 PM – 1:00 PM
                7. 1:00 PM – 1:30 PM
                8. 1:30 PM – 2:00 PM
                9. 2:00 PM – 2:30 PM
                10. 3:00 PM – 3:30 PM
                11. 3:30 PM – 4:00 PM
                12. 4:00 PM – 4:30 PM
                13. 4:30 PM – 5:00 PM
                14. 5:00 PM – 5:30 PM
                15. 5:30 PM – 6:00 PM
                16. 6:00 PM – 6:30 PM
                17. 6:30 PM – 7:00 PM

                Which slot number would you like?"""

def _limit_slots_in_response(text: str) -> str:
    import re
    lines = text.split('\n')
    slot_pattern = re.compile(r'^\d+\.\s+.+?(?:AM|PM|:\d{2})', re.MULTILINE)

    slot_count = 0
    other_lines = []

    for line in text.split('\n'):
        match = re.match(r'^(\d+)\.\s+.+?(?:AM|PM|:\d{2})', line.strip())
        if match:
            if slot_count < 3:
                new_line = re.sub(r'^\d+\.', f'{slot_count + 1}.', line.strip())
                other_lines.append(new_line)
                slot_count += 1
        else:
            other_lines.append(line)

    total_slots = len([l for l in text.split('\n') if re.match(r'^\d+\.\s+.+?(?:AM|PM|:\d{2})', l.strip())])
    if slot_count > 0 and slot_count < total_slots:
        other_lines.append("(Additional slots available - ask for specific time)")

    return '\n'.join(other_lines)

result = _limit_slots_in_response(text)
print('Result:')
print(result)
print()
print('Slot count:', len([l for l in text.split('\n') if re.match(r'^\d+\.\s+.+?(?:AM|PM|:\d{2})', l.strip())]))