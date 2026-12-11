/**
 * Provider portal shell: passcode gate (production only), then header, stats
 * rail, booking queue and detail drawer.
 */
import { useCallback, useEffect, useState } from "react";

import {
  PASSCODE_REQUIRED,
  clearPasscode,
  getPasscode,
  onUnauthorized,
  setPasscode,
} from "./api";

import { AppointmentDetailDrawer } from "./components/AppointmentDetailDrawer";
import { AppointmentQueue } from "./components/AppointmentQueue";
import { AppointmentToolbar } from "./components/AppointmentToolbar";
import { ConfirmDialog } from "./components/ConfirmDialog";
import { NoticeToast } from "./components/NoticeToast";
import { PasscodeScreen } from "./components/PasscodeScreen";
import { ProviderHeader } from "./components/ProviderHeader";
import { StatsPanel } from "./components/StatsPanel";
import { useProviderPortal } from "./hooks/useProviderPortal";
import { formatDateLong, formatTimeRange } from "./utils/format";
import type { AppointmentView } from "./types";

const WRONG_PASSCODE_MESSAGE = "That passcode isn't right.";

export function ProviderPortal() {
  const [unlocked, setUnlocked] = useState(
    () => !PASSCODE_REQUIRED || getPasscode() !== null
  );
  const [passcodeError, setPasscodeError] = useState<string | null>(null);

  useEffect(() => {
    if (!PASSCODE_REQUIRED) return;
    return onUnauthorized(() => {
      setPasscodeError(WRONG_PASSCODE_MESSAGE);
      setUnlocked(false);
    });
  }, []);

  const unlock = useCallback((passcode: string) => {
    setPasscode(passcode);
    setPasscodeError(null);
    setUnlocked(true);
  }, []);

  const lock = useCallback(() => {
    clearPasscode();
    setPasscodeError(null);
    setUnlocked(false);
  }, []);

  if (!unlocked) {
    return <PasscodeScreen error={passcodeError} onUnlock={unlock} />;
  }

  return <PortalContent onLock={PASSCODE_REQUIRED ? lock : undefined} />;
}

/** Mounted only once unlocked, so no data loads before the passcode is set. */
function PortalContent({ onLock }: { onLock?: () => void }) {
  const portal = useProviderPortal();
  const { approve, decline, complete, clearNotice } = portal;
  const [detailId, setDetailId] = useState<number | null>(null);
  const [declineId, setDeclineId] = useState<number | null>(null);

  const detailAppointment =
    detailId === null
      ? null
      : portal.appointments.find((appointment) => appointment.id === detailId) ??
        null;

  const declineAppointment =
    declineId === null
      ? null
      : portal.appointments.find((appointment) => appointment.id === declineId) ??
        null;

  const openDetails = useCallback((appointment: AppointmentView) => {
    setDetailId(appointment.id);
  }, []);

  const closeDetails = useCallback(() => setDetailId(null), []);
  const requestDecline = useCallback((appointmentId: number) => {
    setDeclineId(appointmentId);
  }, []);
  const cancelDecline = useCallback(() => setDeclineId(null), []);

  const confirmDecline = useCallback(async () => {
    if (declineId === null) return;
    await decline(declineId);
    setDeclineId(null);
  }, [declineId, decline]);

  const handleApprove = useCallback(
    (appointmentId: number) => {
      void approve(appointmentId);
    },
    [approve]
  );

  const handleComplete = useCallback(
    (appointmentId: number) => {
      void complete(appointmentId);
    },
    [complete]
  );

  // Success notices are transient; errors stay until dismissed or replaced.
  useEffect(() => {
    if (!portal.notice) return;
    const timer = window.setTimeout(clearNotice, 4000);
    return () => window.clearTimeout(timer);
  }, [portal.notice, clearNotice]);

  const scopeLabel = portal.selectedProvider
    ? `Viewing ${portal.selectedProvider.name} · ${portal.selectedProvider.specialization}`
    : "Hospital-wide view across all doctors";

  const declineDescription = declineAppointment
    ? `${declineAppointment.patient?.name ?? "The patient"}'s appointment on ${formatDateLong(
        declineAppointment.start_time
      )} (${formatTimeRange(
        declineAppointment.start_time,
        declineAppointment.end_time
      )}) will be cancelled. This cannot be undone.`
    : "This booking request will be cancelled. This cannot be undone.";

  return (
    <div className="min-h-screen bg-page">
      <ProviderHeader
        providers={portal.providers}
        selectedProviderId={portal.selectedProviderId}
        onSelectProvider={portal.selectProvider}
        onLock={onLock}
      />

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-8 lg:py-8">
        <div className="grid gap-6 lg:h-[calc(100vh-8rem)] lg:min-h-[560px] lg:grid-cols-[300px_minmax(0,1fr)] lg:gap-10">
          <aside className="lg:sticky lg:top-8 lg:self-start lg:overflow-y-auto lg:px-4">
            <StatsPanel
              stats={portal.stats}
              statusFilter={portal.statusFilter}
              onStatusFilterChange={portal.setStatusFilter}
              scopeLabel={scopeLabel}
            />
          </aside>

          <div className="flex h-[70vh] min-h-[520px] flex-col overflow-hidden rounded-2xl border border-line bg-surface lg:h-full">
            <AppointmentToolbar
              search={portal.search}
              onSearchChange={portal.setSearch}
              dateScope={portal.dateScope}
              onDateScopeChange={portal.setDateScope}
              onRefresh={portal.refresh}
              loading={portal.loading}
              lastUpdated={portal.lastUpdated}
              resultCount={portal.filteredAppointments.length}
              totalCount={portal.stats.total}
            />

            {portal.referenceWarning && (
              <p
                role="status"
                className="border-b border-pending/30 bg-pending-soft px-4 py-2 text-xs text-pending sm:px-6"
              >
                {portal.referenceWarning}
              </p>
            )}

            {portal.error && portal.lastUpdated !== null && (
              <p
                role="alert"
                className="border-b border-danger/30 bg-danger-soft px-4 py-2 text-xs text-danger sm:px-6"
              >
                {portal.error}
              </p>
            )}

            <AppointmentQueue
              appointments={portal.filteredAppointments}
              statusFilter={portal.statusFilter}
              search={portal.search}
              loading={portal.loading}
              error={portal.error}
              lastUpdated={portal.lastUpdated}
              pendingActionId={portal.pendingActionId}
              showProviderName={portal.selectedProviderId === "all"}
              onOpen={openDetails}
              onApprove={handleApprove}
              onDecline={requestDecline}
              onComplete={handleComplete}
              onRetry={portal.refresh}
            />
          </div>
        </div>
      </main>

      <AppointmentDetailDrawer
        appointment={detailAppointment}
        busy={
          detailAppointment !== null &&
          portal.pendingActionId === detailAppointment.id
        }
        actionError={portal.actionError}
        onClose={closeDetails}
        onApprove={handleApprove}
        onDecline={requestDecline}
        onComplete={handleComplete}
      />

      <ConfirmDialog
        open={declineId !== null}
        title="Decline this booking?"
        description={declineDescription}
        confirmLabel="Decline booking"
        busy={declineId !== null && portal.pendingActionId === declineId}
        onConfirm={confirmDecline}
        onCancel={cancelDecline}
      />

      {portal.actionError ? (
        <NoticeToast
          tone="error"
          message={portal.actionError}
          onDismiss={portal.clearActionError}
        />
      ) : portal.notice ? (
        <NoticeToast
          tone="success"
          message={portal.notice}
          onDismiss={portal.clearNotice}
        />
      ) : null}
    </div>
  );
}
