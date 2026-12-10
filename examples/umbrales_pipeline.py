"""Reconstruye las tablas analíticas de Umbrales críticos con Python 3.

Fuente: Erik Contreras Hernández y Sandra Martínez Hernández, Umbrales críticos
del proteccionismo, versión del manuscrito para CIDE de 30 páginas, tablas 3–6 y 9.
La cuenta usa parámetros tabulados. El CVaR se toma de la tabla 9 para
comprobar el cambio relativo reportado en el manuscrito.
"""

from decimal import Decimal


SECTORS = {
    # Cumplimiento, traspaso a precios, elasticidad de exportaciones, peso en PIB.
    "Automotriz": ("0.85", "0.65", "3.40", "0.0575"),
    "Electrónica": ("0.60", "0.78", "2.60", "0.074"),
    "Dispositivos médicos": ("0.70", "0.52", "1.80", "0.030"),
}

# Tasas en puntos porcentuales, en el orden de SECTORS.
SCENARIOS = {
    "Base": ("2.5", "5.0", "2.0"),
    "Escalada": ("10", "15", "8"),
    "Guerra": ("25", "30", "20"),
}

EXPECTED_TOTALS = {
    "Base": Decimal("-0.364645125"),
    "Escalada": Decimal("-1.1584365"),
    "Guerra": Decimal("-2.44587525"),
}


def main():
    print("| Escenario | Sector | Arancel nominal (%) | Cuña efectiva (%) "
          "| Precios (%) | Exportaciones (%) | Contribución (pp del PIB) |")
    print("|---|---|---:|---:|---:|---:|---:|")

    totals = {}
    for scenario, tariffs in SCENARIOS.items():
        total = Decimal(0)
        for (sector, parameters), nominal_tariff in zip(SECTORS.items(), tariffs, strict=True):
            compliance, pass_through, elasticity, weight = map(Decimal, parameters)
            nominal = Decimal(nominal_tariff)
            effective = nominal * (1 - compliance)
            price_change = pass_through * effective
            export_change = -elasticity * price_change
            contribution = weight * export_change
            total += contribution
            print(
                f"| {scenario} | {sector} | {nominal:.2f} | {effective:.3f} | "
                f"{price_change:.4f} | {export_change:.5f} | {contribution:.6f} |"
            )

        if total != EXPECTED_TOTALS[scenario]:
            raise ValueError(f"Total inesperado en {scenario}: {total}")
        totals[scenario] = total

    print("\n## Contribuciones agregadas de primer orden")
    for scenario, total in totals.items():
        print(f"- {scenario}: {total:.2f} pp del PIB.")

    diversification = Decimal("4.1")
    mixed_strategy = Decimal("2.9")
    relative_reduction = (diversification - mixed_strategy) / diversification * 100
    if relative_reduction.quantize(Decimal("0.1")) != Decimal("29.3"):
        raise ValueError("Cambio relativo de CVaR95 distinto al reportado en la tabla 9")
    print("\n## Comparación de CVaR95 con valores de la tabla 9")
    print(f"- Diferencia: {diversification - mixed_strategy:.1f} pp del PIB.")
    print(f"- Reducción relativa: {relative_reduction:.1f}%.")


if __name__ == "__main__":
    main()
