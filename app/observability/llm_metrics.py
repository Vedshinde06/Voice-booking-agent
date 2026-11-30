"""
LLM Observability Module.

Tracks metrics for LLM calls including latency, token usage, success rates, and fallback rates.
"""
import time
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional
from threading import Lock
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)


@dataclass
class LLMCallMetrics:
    """Metrics for a single LLM call."""
    timestamp: datetime
    model: str
    operation: str  # e.g., "collect_info", "select_slot", "classify_confirmation"
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    success: bool = True
    error_type: Optional[str] = None
    fallback_used: bool = False


@dataclass
class LLMAggregatedMetrics:
    """Aggregated metrics for LLM operations."""
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    fallback_calls: int = 0
    total_latency_ms: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    by_operation: Dict[str, Dict] = field(default_factory=dict)
    by_model: Dict[str, Dict] = field(default_factory=dict)
    errors_by_type: Dict[str, int] = field(default_factory=dict)


class LLMMetricsCollector:
    """
    Thread-safe collector for LLM metrics.
    
    Tracks latency, token usage, success rates, and fallback rates per operation.
    """
    
    def __init__(self):
        self._lock = Lock()
        self._metrics: list[LLMCallMetrics] = []
        self._aggregated = LLMAggregatedMetrics()
        self._max_history = 10000  # Keep last 10k calls in memory
    
    def record_call(
        self,
        model: str,
        operation: str,
        latency_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        success: bool = True,
        error_type: Optional[str] = None,
        fallback_used: bool = False,
    ) -> None:
        """Record a single LLM call."""
        call_metrics = LLMCallMetrics(
            timestamp=datetime.utcnow(),
            model=model,
            operation=operation,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            success=success,
            error_type=error_type,
            fallback_used=fallback_used,
        )
        
        with self._lock:
            self._metrics.append(call_metrics)
            if len(self._metrics) > self._max_history:
                self._metrics = self._metrics[-self._max_history:]
            
            self._update_aggregated(call_metrics)
    
    def _update_aggregated(self, call: LLMCallMetrics) -> None:
        """Update aggregated metrics with a new call."""
        agg = self._aggregated
        agg.total_calls += 1
        
        if call.success:
            agg.successful_calls += 1
        else:
            agg.failed_calls += 1
        
        if call.fallback_used:
            agg.fallback_calls += 1
        
        agg.total_latency_ms += call.latency_ms
        agg.total_input_tokens += call.input_tokens
        agg.total_output_tokens += call.output_tokens
        agg.total_tokens += call.total_tokens
        
        # By operation
        if call.operation not in agg.by_operation:
            agg.by_operation[call.operation] = {
                "calls": 0,
                "success": 0,
                "fallback": 0,
                "total_latency_ms": 0.0,
                "total_tokens": 0,
            }
        op = agg.by_operation[call.operation]
        op["calls"] += 1
        if call.success:
            op["success"] += 1
        if call.fallback_used:
            op["fallback"] += 1
        op["total_latency_ms"] += call.latency_ms
        op["total_tokens"] += call.total_tokens
        
        # By model
        if call.model not in agg.by_model:
            agg.by_model[call.model] = {
                "calls": 0,
                "success": 0,
                "total_latency_ms": 0.0,
                "total_tokens": 0,
            }
        mod = agg.by_model[call.model]
        mod["calls"] += 1
        if call.success:
            mod["success"] += 1
        mod["total_latency_ms"] += call.latency_ms
        mod["total_tokens"] += call.total_tokens
        
        # Errors by type
        if call.error_type:
            agg.errors_by_type[call.error_type] = agg.errors_by_type.get(call.error_type, 0) + 1
    
    def get_aggregated(self) -> LLMAggregatedMetrics:
        """Get current aggregated metrics (thread-safe copy)."""
        with self._lock:
            # Return a copy to avoid mutation
            import copy
            return copy.deepcopy(self._aggregated)
    
    def get_recent_calls(self, limit: int = 100) -> list[LLMCallMetrics]:
        """Get recent call metrics."""
        with self._lock:
            return self._metrics[-limit:]
    
    def get_summary(self) -> dict:
        """Get a human-readable summary of metrics."""
        agg = self.get_aggregated()
        
        avg_latency = agg.total_latency_ms / agg.total_calls if agg.total_calls > 0 else 0
        success_rate = agg.successful_calls / agg.total_calls if agg.total_calls > 0 else 0
        fallback_rate = agg.fallback_calls / agg.total_calls if agg.total_calls > 0 else 0
        
        return {
            "total_calls": agg.total_calls,
            "successful_calls": agg.successful_calls,
            "failed_calls": agg.failed_calls,
            "fallback_calls": agg.fallback_calls,
            "success_rate": round(success_rate, 4),
            "fallback_rate": round(fallback_rate, 4),
            "avg_latency_ms": round(avg_latency, 2),
            "total_tokens": agg.total_tokens,
            "total_input_tokens": agg.total_input_tokens,
            "total_output_tokens": agg.total_output_tokens,
            "by_operation": {
                op: {
                    "calls": data["calls"],
                    "success_rate": round(data["success"] / data["calls"], 4) if data["calls"] > 0 else 0,
                    "fallback_rate": round(data["fallback"] / data["calls"], 4) if data["calls"] > 0 else 0,
                    "avg_latency_ms": round(data["total_latency_ms"] / data["calls"], 2) if data["calls"] > 0 else 0,
                }
                for op, data in agg.by_operation.items()
            },
            "by_model": {
                model: {
                    "calls": data["calls"],
                    "success_rate": round(data["success"] / data["calls"], 4) if data["calls"] > 0 else 0,
                    "avg_latency_ms": round(data["total_latency_ms"] / data["calls"], 2) if data["calls"] > 0 else 0,
                }
                for model, data in agg.by_model.items()
            },
            "errors_by_type": agg.errors_by_type,
        }
    
    def reset(self) -> None:
        """Reset all metrics."""
        with self._lock:
            self._metrics.clear()
            self._aggregated = LLMAggregatedMetrics()


# Global metrics collector instance
_metrics_collector: Optional[LLMMetricsCollector] = None


def get_metrics_collector() -> LLMMetricsCollector:
    """Get or create the global metrics collector."""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = LLMMetricsCollector()
    return _metrics_collector


@asynccontextmanager
async def track_llm_call(model: str, operation: str):
    """
    Async context manager to track LLM call metrics.
    
    Usage:
        async with track_llm_call("llama-3.3-70b-versatile", "collect_info") as tracker:
            result = await llm.ainvoke(...)
            tracker.set_tokens(input_tokens=100, output_tokens=50)
            tracker.set_success(True)
    """
    collector = get_metrics_collector()
    start_time = time.perf_counter()
    
    class Tracker:
        def __init__(self):
            self.input_tokens = 0
            self.output_tokens = 0
            self.success = True
            self.error_type = None
            self.fallback_used = False
        
        def set_tokens(self, input_tokens: int = 0, output_tokens: int = 0):
            self.input_tokens = input_tokens
            self.output_tokens = output_tokens
        
        def set_success(self, success: bool, error_type: str = None):
            self.success = success
            self.error_type = error_type
        
        def set_fallback(self, fallback_used: bool):
            self.fallback_used = fallback_used
    
    tracker = Tracker()
    try:
        yield tracker
    except Exception as e:
        tracker.set_success(False, error_type=type(e).__name__)
        raise
    finally:
        latency_ms = (time.perf_counter() - start_time) * 1000
        collector.record_call(
            model=model,
            operation=operation,
            latency_ms=latency_ms,
            input_tokens=tracker.input_tokens,
            output_tokens=tracker.output_tokens,
            success=tracker.success,
            error_type=tracker.error_type,
            fallback_used=tracker.fallback_used,
        )


def log_metrics_summary() -> None:
    """Log current metrics summary."""
    collector = get_metrics_collector()
    summary = collector.get_summary()
    logger.info(f"LLM Metrics Summary: {summary}")