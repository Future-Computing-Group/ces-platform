"""
Structured error handling for CES backend.

This module provides:
- Custom exception classes with error codes
- Error response formatting
- Logging integration
- Recovery suggestions
"""

from enum import Enum
from typing import Optional, Dict, Any
from datetime import datetime
import traceback
import logging

# Configure logging
logger = logging.getLogger("ces.errors")


class ErrorCode(str, Enum):
    """Standardized error codes for the API."""

    # Validation errors (1xxx)
    VALIDATION_ERROR = "E1000"
    INVALID_TOPOLOGY = "E1001"
    INVALID_SERVER_COUNT = "E1002"
    INVALID_PRICING_MODEL = "E1003"
    INVALID_DDPG_CONFIG = "E1004"
    INVALID_GREEDY_CONFIG = "E1005"
    INVALID_LYAPUNOV_CONFIG = "E1006"
    INVALID_SERVER_CONFIG = "E1007"
    MISSING_REQUIRED_FIELD = "E1008"

    # Experiment errors (2xxx)
    EXPERIMENT_NOT_FOUND = "E2000"
    EXPERIMENT_ALREADY_EXISTS = "E2001"
    EXPERIMENT_NOT_RUNNING = "E2002"
    EXPERIMENT_ALREADY_COMPLETED = "E2003"
    EXPERIMENT_FAILED = "E2004"
    EXPERIMENT_CANCELLED = "E2005"

    # Execution errors (3xxx)
    SIMULATION_START_FAILED = "E3000"
    SIMULATION_CRASHED = "E3001"
    TMUX_SESSION_FAILED = "E3002"
    SSH_CONNECTION_FAILED = "E3003"
    REMOTE_EXECUTION_FAILED = "E3004"
    PROCESS_TIMEOUT = "E3005"

    # Resource errors (4xxx)
    OUTPUT_NOT_FOUND = "E4000"
    MODEL_NOT_FOUND = "E4001"
    CONFIG_FILE_ERROR = "E4002"
    DISK_SPACE_ERROR = "E4003"
    MEMORY_ERROR = "E4004"

    # System errors (5xxx)
    DATABASE_ERROR = "E5000"
    INTERNAL_ERROR = "E5001"
    SERVICE_UNAVAILABLE = "E5002"


class CesException(Exception):
    """Base exception for CES backend."""

    def __init__(
        self,
        message: str,
        error_code: ErrorCode = ErrorCode.INTERNAL_ERROR,
        details: Optional[Dict[str, Any]] = None,
        recovery_hint: Optional[str] = None,
        cause: Optional[Exception] = None
    ):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.details = details or {}
        self.recovery_hint = recovery_hint
        self.cause = cause
        self.timestamp = datetime.utcnow().isoformat()

        # Log the error
        logger.error(
            f"[{error_code.value}] {message}",
            extra={
                "error_code": error_code.value,
                "details": details,
                "recovery_hint": recovery_hint
            }
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to API response format."""
        response = {
            "error": True,
            "error_code": self.error_code.value,
            "message": self.message,
            "timestamp": self.timestamp
        }

        if self.details:
            response["details"] = self.details

        if self.recovery_hint:
            response["recovery_hint"] = self.recovery_hint

        return response


# Backward-compatible alias for older imports.
EisimException = CesException


# Specific Exception Classes

class ValidationError(CesException):
    """Raised when input validation fails."""

    def __init__(
        self,
        message: str,
        field: Optional[str] = None,
        value: Any = None,
        error_code: ErrorCode = ErrorCode.VALIDATION_ERROR
    ):
        details = {}
        if field:
            details["field"] = field
        if value is not None:
            details["value"] = str(value)[:100]  # Truncate long values

        super().__init__(
            message=message,
            error_code=error_code,
            details=details,
            recovery_hint="Please check the input parameters and try again."
        )


class ExperimentNotFoundError(CesException):
    """Raised when an experiment is not found."""

    def __init__(self, exp_id: str):
        super().__init__(
            message=f"Experiment '{exp_id}' not found",
            error_code=ErrorCode.EXPERIMENT_NOT_FOUND,
            details={"experiment_id": exp_id},
            recovery_hint="Check the experiment ID and ensure it was created successfully."
        )


class ExperimentNotRunningError(CesException):
    """Raised when trying to stop a non-running experiment."""

    def __init__(self, exp_id: str, current_status: str):
        super().__init__(
            message=f"Experiment '{exp_id}' is not running (status: {current_status})",
            error_code=ErrorCode.EXPERIMENT_NOT_RUNNING,
            details={
                "experiment_id": exp_id,
                "current_status": current_status
            },
            recovery_hint="This experiment may have already completed or was cancelled."
        )


class SimulationStartError(CesException):
    """Raised when simulation fails to start."""

    def __init__(self, message: str, cause: Optional[Exception] = None):
        super().__init__(
            message=message,
            error_code=ErrorCode.SIMULATION_START_FAILED,
            recovery_hint="Check the simulation configuration and system resources.",
            cause=cause
        )


class SimulationCrashError(CesException):
    """Raised when simulation crashes during execution."""

    def __init__(self, exp_id: str, exit_code: int, last_log: Optional[str] = None):
        details = {
            "experiment_id": exp_id,
            "exit_code": exit_code
        }
        if last_log:
            details["last_log"] = last_log[:500]  # Truncate

        super().__init__(
            message=f"Simulation crashed with exit code {exit_code}",
            error_code=ErrorCode.SIMULATION_CRASHED,
            details=details,
            recovery_hint="Check the simulation logs for error details. Common causes: "
                         "out of memory, invalid configuration, or missing dependencies."
        )


class SSHConnectionError(CesException):
    """Raised when SSH connection fails."""

    def __init__(self, target_host: str, message: str):
        super().__init__(
            message=f"Failed to connect to {target_host}: {message}",
            error_code=ErrorCode.SSH_CONNECTION_FAILED,
            details={"target_host": target_host},
            recovery_hint="Verify SSH key, network connectivity, and target host availability."
        )


class OutputNotFoundError(CesException):
    """Raised when experiment output is not found."""

    def __init__(self, exp_id: str, output_type: str = "output"):
        super().__init__(
            message=f"Output not found for experiment '{exp_id}'",
            error_code=ErrorCode.OUTPUT_NOT_FOUND,
            details={
                "experiment_id": exp_id,
                "output_type": output_type
            },
            recovery_hint="Ensure the experiment completed successfully. "
                         "Output files are generated after simulation completion."
        )


class DatabaseError(CesException):
    """Raised when database operations fail."""

    def __init__(self, message: str, operation: str, cause: Optional[Exception] = None):
        super().__init__(
            message=f"Database error during {operation}: {message}",
            error_code=ErrorCode.DATABASE_ERROR,
            details={"operation": operation},
            recovery_hint="This may be a transient error. Try again or check database integrity.",
            cause=cause
        )


# Error Response Utilities
def create_error_response(
    error: Exception,
    include_traceback: bool = False
) -> Dict[str, Any]:
    """
    Create a standardized error response from any exception.

    Args:
        error: The exception to convert
        include_traceback: Whether to include traceback (only for development)

    Returns:
        Dictionary suitable for JSON response
    """
    if isinstance(error, CesException):
        response = error.to_dict()
    else:
        # Handle unexpected exceptions
        response = {
            "error": True,
            "error_code": ErrorCode.INTERNAL_ERROR.value,
            "message": str(error) or "An unexpected error occurred",
            "timestamp": datetime.utcnow().isoformat()
        }

    if include_traceback:
        response["traceback"] = traceback.format_exc()

    return response


def log_error(error: Exception, context: Optional[Dict[str, Any]] = None):
    """
    Log an error with context information.

    Args:
        error: The exception to log
        context: Additional context information
    """
    if isinstance(error, CesException):
        logger.error(
            f"[{error.error_code.value}] {error.message}",
            extra={
                "error_code": error.error_code.value,
                "details": error.details,
                "context": context,
                "traceback": traceback.format_exc()
            }
        )
    else:
        logger.error(
            f"[UNEXPECTED] {str(error)}",
            extra={
                "error_type": type(error).__name__,
                "context": context,
                "traceback": traceback.format_exc()
            }
        )


# Recovery Utilities

async def attempt_recovery(
    error: CesException,
    exp_id: Optional[str] = None
) -> bool:
    """
    Attempt to recover from certain errors.

    Args:
        error: The exception that occurred
        exp_id: Optional experiment ID for context

    Returns:
        True if recovery was successful, False otherwise
    """
    # Currently, we don't implement automatic recovery
    # This is a placeholder for future functionality
    logger.info(f"Recovery attempted for error {error.error_code}")
    return False


def get_recovery_suggestions(error_code: ErrorCode) -> list[str]:
    """
    Get recovery suggestions for a specific error code.

    Args:
        error_code: The error code

    Returns:
        List of recovery suggestions
    """
    suggestions = {
        ErrorCode.VALIDATION_ERROR: [
            "Check all required fields are provided",
            "Verify parameter values are within valid ranges",
            "Review the API documentation for correct parameter formats"
        ],
        ErrorCode.EXPERIMENT_NOT_FOUND: [
            "Verify the experiment ID is correct",
            "Check if the experiment was created successfully",
            "List all experiments to find the correct ID"
        ],
        ErrorCode.SIMULATION_CRASHED: [
            "Check the simulation logs for specific errors",
            "Verify the server has sufficient memory and CPU",
            "Try with a smaller simulation (fewer servers/iterations)",
            "Ensure Java and Maven are properly installed"
        ],
        ErrorCode.SSH_CONNECTION_FAILED: [
            "Verify the SSH key is correct and has proper permissions",
            "Check network connectivity to the target host",
            "Ensure the target host is running and accessible",
            "Verify firewall rules allow SSH connections"
        ],
        ErrorCode.DATABASE_ERROR: [
            "Try the operation again (may be transient)",
            "Check available disk space",
            "Restart the backend service if errors persist"
        ],
    }

    return suggestions.get(error_code, [
        "Please try again",
        "If the problem persists, contact support"
    ])
