import asyncio
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from app.services.doctor_cache import DoctorCache

async def test():
    cache = DoctorCache()
    doctors = await cache.get_doctors()
    print(f"Doctors from cache: {len(doctors)}")
    for d in doctors:
        print(f"  {d.id}. {d.name}, {d.specialization}, service: {d.service_name}")
    
    block = cache.get_system_prompt_block()
    print(f"\nDoctor block:\n{block}")

asyncio.run(test())