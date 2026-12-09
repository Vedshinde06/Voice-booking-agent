/**
 * State and data loading for the provider portal.
 *
 * Reference data (doctors, patients, services) and appointments are loaded in
 * one pass and joined client-side. Filters and search then run in memory, which
 * keeps switching doctors and statuses instant.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  ProviderApiError,
  listAppointments,
  listPatients,
  listProviders,
  listServicesForProviders,
  updateAppointmentStatus,
} from "../api";
import { isInDateScope, parseIso } from "../utils/format";
import type {
  Appointment,
  AppointmentStatus,
  AppointmentView,
  DateScope,
  Patient,
  Provider,
  ProviderSelection,
  Service,
  StatusFilter,
} from "../types";

const STORAGE_KEY = "provider_portal_doctor_id";

interface PortalData {
  providers: Provider[];
  patients: Patient[];
  services: Service[];
  appointments: Appointment[];
}

const EMPTY_DATA: PortalData = {
  providers: [],
  patients: [],
  services: [],
  appointments: [],
};

const NOTICE_BY_STATUS: Record<AppointmentStatus, string> = {
  pending: "Appointment moved back to pending.",
  confirmed: "Appointment approved.",
  cancelled: "Appointment declined.",
  completed: "Appointment marked complete.",
};

function readStoredSelection(): ProviderSelection {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw || raw === "all") return "all";
    const parsed = Number(raw);
    return Number.isInteger(parsed) && parsed > 0 ? parsed : "all";
  } catch {
    return "all";
  }
}

function persistSelection(selection: ProviderSelection): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, String(selection));
  } catch {
    // Storage can be unavailable (private mode); selection still works in-session.
  }
}

function errorMessage(error: unknown): string {
  return error instanceof ProviderApiError
    ? error.message
    : "Something went wrong. Please try again.";
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export interface PortalStats extends Record<AppointmentStatus, number> {
  total: number;
}

export function useProviderPortal() {
  const [data, setData] = useState<PortalData>(EMPTY_DATA);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [referenceWarning, setReferenceWarning] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const [selectedProviderId, setSelectedProviderId] =
    useState<ProviderSelection>(readStoredSelection);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [dateScope, setDateScope] = useState<DateScope>("all");
  const [search, setSearch] = useState("");

  const [pendingActionId, setPendingActionId] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [reloadToken, setReloadToken] = useState(0);
  const requestSeq = useRef(0);
  const pendingActionRef = useRef<number | null>(null);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadToken((token) => token + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const sequence = requestSeq.current + 1;
    requestSeq.current = sequence;

    void (async () => {
      // Providers load first so services can be fetched per provider.
      const providersResult = await Promise.allSettled([
        listProviders(controller.signal),
      ]).then(([result]) => result);

      if (controller.signal.aborted || sequence !== requestSeq.current) {
        return;
      }

      const providers =
        providersResult.status === "fulfilled" ? providersResult.value : [];

      const [patients, services, appointments] = await Promise.allSettled([
        listPatients(controller.signal),
        listServicesForProviders(
          providers.map((provider) => provider.id),
          controller.signal
        ),
        listAppointments(controller.signal),
      ]);

      if (controller.signal.aborted || sequence !== requestSeq.current) {
        return;
      }

      if (appointments.status === "rejected") {
        if (!isAbortError(appointments.reason)) {
          setError(errorMessage(appointments.reason));
        }
        setLoading(false);
        return;
      }

      const referenceFailed =
        providersResult.status === "rejected" ||
        patients.status === "rejected" ||
        services.status === "rejected";

      setData({
        providers,
        patients: patients.status === "fulfilled" ? patients.value : [],
        services: services.status === "fulfilled" ? services.value : [],
        appointments: appointments.value,
      });
      setReferenceWarning(
        referenceFailed
          ? "Some doctor, patient or service details could not be loaded. Try refreshing."
          : null
      );
      setLastUpdated(new Date());
      setLoading(false);
    })();

    return () => controller.abort();
  }, [reloadToken]);

  const selectProvider = useCallback((selection: ProviderSelection) => {
    setSelectedProviderId(selection);
    persistSelection(selection);
  }, []);

  // Falls back to the hospital-wide view if a stored doctor is no longer active.
  const effectiveSelectedProviderId: ProviderSelection =
    selectedProviderId === "all" ||
    data.providers.some((provider) => provider.id === selectedProviderId)
      ? selectedProviderId
      : "all";

  const lookups = useMemo(
    () => ({
      providers: new Map(data.providers.map((provider) => [provider.id, provider])),
      patients: new Map(data.patients.map((patient) => [patient.id, patient])),
      services: new Map(data.services.map((service) => [service.id, service])),
    }),
    [data.providers, data.patients, data.services]
  );

  const appointments = useMemo<AppointmentView[]>(
    () =>
      data.appointments.map((appointment) => ({
        ...appointment,
        patient: lookups.patients.get(appointment.user_id) ?? null,
        provider: lookups.providers.get(appointment.provider_id) ?? null,
        service: lookups.services.get(appointment.service_id) ?? null,
      })),
    [data.appointments, lookups]
  );

  const scopedAppointments = useMemo(
    () =>
      effectiveSelectedProviderId === "all"
        ? appointments
        : appointments.filter(
            (appointment) =>
              appointment.provider_id === effectiveSelectedProviderId
          ),
    [appointments, effectiveSelectedProviderId]
  );

  const stats = useMemo<PortalStats>(() => {
    const counts: PortalStats = {
      pending: 0,
      confirmed: 0,
      cancelled: 0,
      completed: 0,
      total: 0,
    };

    for (const appointment of scopedAppointments) {
      counts[appointment.status] += 1;
      counts.total += 1;
    }

    return counts;
  }, [scopedAppointments]);

  const filteredAppointments = useMemo(() => {
    const query = search.trim().toLowerCase();

    const rows = scopedAppointments.filter((appointment) => {
      if (statusFilter !== "all" && appointment.status !== statusFilter) {
        return false;
      }
      if (!isInDateScope(appointment.start_time, dateScope)) {
        return false;
      }
      if (!query) {
        return true;
      }

      return [
        appointment.patient?.name,
        appointment.patient?.phone,
        appointment.service?.name,
        appointment.provider?.name,
      ].some((value) => value?.toLowerCase().includes(query));
    });

    const direction = dateScope === "past" ? -1 : 1;
    return [...rows].sort(
      (first, second) =>
        direction * (parseIso(first.start_time) - parseIso(second.start_time))
    );
  }, [scopedAppointments, statusFilter, dateScope, search]);

  const runStatusUpdate = useCallback(
    async (appointmentId: number, status: AppointmentStatus) => {
      // Ref guard blocks a second click before React re-renders the button.
      if (pendingActionRef.current !== null) return;

      pendingActionRef.current = appointmentId;
      setPendingActionId(appointmentId);
      setNotice(null);
      setActionError(null);

      try {
        const updated = await updateAppointmentStatus(appointmentId, status);
        setData((previous) => ({
          ...previous,
          appointments: previous.appointments.map((appointment) =>
            appointment.id === appointmentId ? updated : appointment
          ),
        }));
        setNotice(NOTICE_BY_STATUS[status]);
      } catch (updateError) {
        setActionError(errorMessage(updateError));
      } finally {
        pendingActionRef.current = null;
        setPendingActionId(null);
      }
    },
    []
  );

  const approve = useCallback(
    (appointmentId: number) => runStatusUpdate(appointmentId, "confirmed"),
    [runStatusUpdate]
  );

  const decline = useCallback(
    (appointmentId: number) => runStatusUpdate(appointmentId, "cancelled"),
    [runStatusUpdate]
  );

  const complete = useCallback(
    (appointmentId: number) => runStatusUpdate(appointmentId, "completed"),
    [runStatusUpdate]
  );

  const clearNotice = useCallback(() => setNotice(null), []);
  const clearActionError = useCallback(() => setActionError(null), []);

  const selectedProvider =
    effectiveSelectedProviderId === "all"
      ? null
      : data.providers.find(
          (provider) => provider.id === effectiveSelectedProviderId
        ) ?? null;

  return {
    providers: data.providers,
    appointments,
    filteredAppointments,
    stats,
    selectedProvider,
    selectedProviderId: effectiveSelectedProviderId,
    statusFilter,
    dateScope,
    search,
    loading,
    error,
    referenceWarning,
    lastUpdated,
    pendingActionId,
    notice,
    actionError,
    selectProvider,
    setStatusFilter,
    setDateScope,
    setSearch,
    refresh,
    approve,
    decline,
    complete,
    clearNotice,
    clearActionError,
  };
}
