#!/usr/bin/env python3
"""Entry point principale per i sensori."""
import argparse
import logging
import sys
from pathlib import Path

from sensors.orchestrator import Orchestrator


def setup_logging(log_level: str) -> None:
    """Configura il logging.

    Args:
        log_level: Livello di log (DEBUG, INFO, WARNING, ERROR)
    """
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def main():
    """Funzione principale."""
    parser = argparse.ArgumentParser(description="Sensore Individuale v1.0")
    parser.add_argument(
        "--config",
        type=str,
        default="/app/config/sensors-config.yaml",
        help="Percorso file configurazione",
    )
    parser.add_argument(
        "--sensor-id",
        type=str,
        required=True,
        help="ID del sensore da eseguire (obbligatorio)",
    )
    parser.add_argument(
        "--sensor-type",
        type=str,
        required=True,
        choices=["telemetry", "quality"],
        help="Tipo sensore: telemetry|quality (obbligatorio)",
    )
    parser.add_argument(
        "--log",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Livello di log (DEBUG, INFO, WARNING, ERROR)",
    )

    args = parser.parse_args()

    # Configurazione logging
    setup_logging(args.log)
    logger = logging.getLogger(__name__)

    logger.info("Sensore Individuale v1.0")
    logger.info(f"Configurazione: {args.config}")
    logger.info(f"Sensore ID: {args.sensor_id}")
    logger.info(f"Tipo: {args.sensor_type}")
    logger.info(f"Log Level: {args.log}")

    # Crea orchestrator
    orchestrator = Orchestrator()

    # Carica configurazione
    try:
        orchestrator.load_config(args.config)
    except Exception as e:
        logger.error(f"Errore caricamento configurazione: {e}")
        sys.exit(1)

    # Avvia il sensore specifico
    try:
        orchestrator.run_single_sensor(args.sensor_id, args.sensor_type)
    except Exception as e:
        logger.error(f"Errore esecuzione sensore: {e}")
        sys.exit(1)

    logger.info(f"Sensore {args.sensor_id} completato con successo")
    sys.exit(0)


if __name__ == "__main__":
    main()
