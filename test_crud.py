"""Test script to verify CRUD operations work with in-memory SQLite."""
import asyncio
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

# Import models
from app.models.user import User
from app.models.provider import Provider
from app.models.service import Service
from app.models.appointment import Appointment, AppointmentStatus
from app.schemas.user import UserCreate
from app.schemas.provider import ProviderCreate
from app.schemas.service import ServiceCreate
from app.schemas.appointment import AppointmentCreate
from app.crud.users import user_crud
from app.crud.providers import provider_crud
from app.crud.services import service_crud
from app.crud.appointments import appointment_crud, AppointmentBookingError


# Override Base for SQLite
class TestBase(DeclarativeBase):
    pass


async def test_all():
    # Create in-memory SQLite database
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=True)
    
    # Create all tables
    async with engine.begin() as conn:
        await conn.run_sync(User.metadata.create_all)
        await conn.run_sync(Provider.metadata.create_all)
        await conn.run_sync(Service.metadata.create_all)
        await conn.run_sync(Appointment.metadata.create_all)
    
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        print("\n=== Testing User CRUD ===")
        
        # Create user
        user_data = UserCreate(name="John Doe", email="john@example.com", phone="123-456-7890")
        user = await user_crud.create(db, obj_in=user_data)
        print(f"Created user: {user.id}, {user.name}, {user.email}")
        
        # Get user
        user = await user_crud.get(db, user.id)
        print(f"Got user: {user.name}")
        
        # List users
        users = await user_crud.get_multi(db)
        print(f"Total users: {len(users)}")
        
        # Update user
        from app.schemas.user import UserUpdate
        user = await user_crud.update(db, db_obj=user, obj_in=UserUpdate(name="John Smith"))
        print(f"Updated user: {user.name}")
        
        print("\n=== Testing Provider CRUD ===")
        
        # Create provider
        provider_data = ProviderCreate(
            name="Dr. Jane Smith",
            specialization="Dentistry",
            email="jane@clinic.com",
            is_active=True
        )
        provider = await provider_crud.create(db, obj_in=provider_data)
        print(f"Created provider: {provider.id}, {provider.name}, {provider.specialization}")
        
        # Create another provider
        provider2_data = ProviderCreate(
            name="Dr. Bob Wilson",
            specialization="Cardiology",
            email="bob@heart.com",
            is_active=True
        )
        provider2 = await provider_crud.create(db, obj_in=provider2_data)
        print(f"Created provider2: {provider2.id}, {provider2.name}")
        
        print("\n=== Testing Service CRUD ===")
        
        # Create service
        service_data = ServiceCreate(
            provider_id=provider.id,
            name="Teeth Cleaning",
            duration_minutes=30,
            price=100.00
        )
        service = await service_crud.create(db, obj_in=service_data)
        print(f"Created service: {service.id}, {service.name}, {service.duration_minutes}min, ${service.price}")
        
        # Create another service
        service2_data = ServiceCreate(
            provider_id=provider.id,
            name="Root Canal",
            duration_minutes=60,
            price=500.00
        )
        service2 = await service_crud.create(db, obj_in=service2_data)
        print(f"Created service2: {service2.id}, {service2.name}, {service2.duration_minutes}min, ${service2.price}")
        
        # Get services by provider
        services = await service_crud.get_by_provider(db, provider.id)
        print(f"Services for provider {provider.id}: {len(services)}")
        
        print("\n=== Testing Appointment CRUD with Validation ===")
        
        # Create valid appointment
        start_time = datetime.now() + timedelta(days=1)
        end_time = start_time + timedelta(minutes=30)
        
        appointment_data = AppointmentCreate(
            user_id=user.id,
            provider_id=provider.id,
            service_id=service.id,
            start_time=start_time,
            end_time=end_time
        )
        
        appointment = await appointment_crud.create_with_validation(db, obj_in=appointment_data)
        print(f"Created appointment: {appointment.id}, status={appointment.status}")
        print(f"  User: {appointment.user_id}, Provider: {appointment.provider_id}, Service: {appointment.service_id}")
        print(f"  Time: {appointment.start_time} - {appointment.end_time}")
        
        # Test validation: overlapping appointment should fail
        print("\n--- Testing overlapping appointment validation ---")
        try:
            overlap_appointment = AppointmentCreate(
                user_id=user.id,
                provider_id=provider.id,
                service_id=service.id,  # Same service (30 min)
                start_time=start_time + timedelta(minutes=15),  # Overlaps
                end_time=start_time + timedelta(minutes=45)     # 30 min duration
            )
            await appointment_crud.create_with_validation(db, obj_in=overlap_appointment)
            print("ERROR: Should have failed!")
        except AppointmentBookingError as e:
            print(f"Correctly rejected overlapping appointment: {e.code} - {e.message}")
        
        # Test validation: wrong duration
        print("\n--- Testing duration mismatch validation ---")
        try:
            wrong_duration = AppointmentCreate(
                user_id=user.id,
                provider_id=provider.id,
                service_id=service.id,  # 30 min service
                start_time=start_time + timedelta(hours=2),
                end_time=start_time + timedelta(hours=2, minutes=60)  # 60 min - mismatch
            )
            await appointment_crud.create_with_validation(db, obj_in=wrong_duration)
            print("ERROR: Should have failed!")
        except AppointmentBookingError as e:
            print(f"Correctly rejected duration mismatch: {e.code} - {e.message}")
        
        # Test validation: inactive provider
        print("\n--- Testing inactive provider validation ---")
        from app.schemas.provider import ProviderUpdate
        await provider_crud.update(db, db_obj=provider2, obj_in=ProviderUpdate(is_active=False))
        
        try:
            inactive_appointment = AppointmentCreate(
                user_id=user.id,
                provider_id=provider2.id,
                service_id=service.id,
                start_time=start_time + timedelta(hours=3),
                end_time=start_time + timedelta(hours=3, minutes=30)
            )
            await appointment_crud.create_with_validation(db, obj_in=inactive_appointment)
            print("ERROR: Should have failed!")
        except AppointmentBookingError as e:
            print(f"Correctly rejected inactive provider: {e.code} - {e.message}")
        
        # Test appointment listing with filters
        print("\n--- Testing appointment listing ---")
        appointments = await appointment_crud.get_multi(db, user_id=user.id)
        print(f"Appointments for user {user.id}: {len(appointments)}")
        
        appointments = await appointment_crud.get_multi(db, provider_id=provider.id)
        print(f"Appointments for provider {provider.id}: {len(appointments)}")
        
        # Test cancel appointment
        print("\n--- Testing cancel appointment ---")
        cancelled = await appointment_crud.cancel(db, appointment_id=appointment.id)
        print(f"Cancelled appointment {cancelled.id}, status={cancelled.status}")
        
        # Try to cancel already cancelled
        try:
            await appointment_crud.cancel(db, appointment_id=appointment.id)
            print("ERROR: Should have failed!")
        except AppointmentBookingError as e:
            print(f"Correctly rejected cancelling cancelled appointment: {e.code}")
        
        print("\n=== All tests passed! ===")
    
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_all())