"""Curated US equity universe (S&P 500 + Nasdaq 100 + major ETFs) for TradeRadar."""

from __future__ import annotations

CORE_ETFS: list[str] = [
    "SPY", "QQQ", "IWM", "DIA", "SMH", "XLK", "XLF", "XLE", "XLV", "XLI",
    "XLP", "XLY", "XLU", "XLB", "XLRE", "XLC", "TLT", "GLD", "SLV",
]

NASDAQ_100: list[str] = [
    "AAPL", "ABNB", "ADBE", "ADI", "ADP", "ADSK", "AEP", "AMAT", "AMD", "AMGN",
    "AMZN", "ANSS", "APP", "ARM", "ASML", "AVGO", "AXON", "AZN", "BIIB", "BKNG",
    "BKR", "CCEP", "CDNS", "CDW", "CEG", "CHTR", "CMCSA", "COST", "CPRT", "CRWD",
    "CSCO", "CSGP", "CSX", "CTAS", "CTSH", "DASH", "DDOG", "DLTR", "DXCM", "EA",
    "EXC", "FANG", "FAST", "FTNT", "GEHC", "GFS", "GILD", "GOOG", "GOOGL", "HON",
    "IDXX", "INTC", "INTU", "ISRG", "KDP", "KHC", "KLAC", "LIN", "LRCX", "LULU",
    "MAR", "MCHP", "MDB", "MDLZ", "MELI", "META", "MNST", "MRVL", "MSFT", "MSTR",
    "MU", "NFLX", "NVDA", "NXPI", "ODFL", "ON", "ORLY", "PANW", "PAYX", "PCAR",
    "PDD", "PEP", "PLTR", "PYPL", "QCOM", "REGN", "ROP", "ROST", "SBUX", "SNPS",
    "TEAM", "TMUS", "TSLA", "TTD", "TTWO", "TXN", "VRSK", "VRTX", "WBD", "WDAY",
    "XEL", "ZS",
]

SP500_ADDITIONAL: list[str] = [
    "A", "ABBV", "ABT", "ACGL", "ACN", "ADM", "AEE", "AES", "AFL", "AIG",
    "AIZ", "AJG", "AKAM", "ALB", "ALGN", "ALL", "ALLE", "AMCR", "AME", "AMP",
    "AMT", "ANET", "AON", "AOS", "APA", "APD", "APH", "APO", "APTV", "ARE",
    "ATO", "AVB", "AVY", "AWK", "AXP", "AZO", "BA", "BAC", "BALL", "BAX",
    "BBY", "BDX", "BEN", "BF-B", "BG", "BK", "BLDR", "BLK", "BMY", "BR",
    "BRK-B", "BRO", "BSX", "BX", "BXP", "C", "CAG", "CAH", "CARR", "CAT",
    "CB", "CBOE", "CBRE", "CCI", "CCL", "CF", "CFG", "CHD", "CHRW", "CI",
    "CINF", "CL", "CLX", "CMA", "CME", "CMG", "CMI", "CMS", "CNC", "CNP",
    "COF", "COIN", "COO", "COP", "COR", "CPAY", "CPB", "CPT", "CRL", "CRM",
    "CTRA", "CTVA", "CVS", "CVX", "CZR", "D", "DAL", "DAY", "DD", "DE",
    "DECK", "DELL", "DG", "DGX", "DHI", "DHR", "DIS", "DLR", "DOC", "DOV",
    "DOW", "DPZ", "DRI", "DTE", "DUK", "DVA", "DVN", "DXC", "ECL", "ED",
    "EFX", "EG", "EIX", "EL", "ELV", "EMN", "EMR", "ENPH", "EOG", "EPAM",
    "EQIX", "EQR", "EQT", "ERIE", "ES", "ESS", "ETN", "ETR", "EVRG", "EW",
    "EXPD", "EXPE", "EXR", "F", "FDS", "FDX", "FE", "FFIV", "FI", "FICO",
    "FIS", "FITB", "FMC", "FOX", "FOXA", "FRT", "FSLR", "FTV", "GD", "GDDY",
    "GE", "GEN", "GEV", "GIS", "GL", "GLW", "GM", "GNRC", "GPC", "GPN",
    "GRMN", "GS", "GWW", "HAL", "HAS", "HBAN", "HCA", "HD", "HIG", "HII",
    "HLT", "HOLX", "HPE", "HPQ", "HRL", "HSIC", "HST", "HSY", "HUBB", "HUM",
    "HWM", "IBM", "ICE", "IEX", "IFF", "INCY", "INVH", "IP", "IPG", "IQV",
    "IR", "IRM", "IT", "ITW", "IVZ", "J", "JBHT", "JBL", "JCI", "JKHY",
    "JNJ", "JPM", "K", "KDP", "KEY", "KEYS", "KIM", "KKR", "KMB", "KMI",
    "KMX", "KO", "KR", "KVUE", "L", "LDOS", "LEN", "LH", "LHX", "LII",
    "LKQ", "LLY", "LMT", "LNT", "LOW", "LUV", "LVS", "LW", "LYB", "LYV",
    "MA", "MAA", "MAS", "MCD", "MCK", "MCO", "MDT", "MET", "MGM", "MHK",
    "MKC", "MKTX", "MLM", "MMC", "MMM", "MO", "MOH", "MOS", "MPC", "MPWR",
    "MRK", "MS", "MSCI", "MSI", "MTB", "MTCH", "MTD", "NCLH", "NDAQ", "NDSN",
    "NEE", "NEM", "NI", "NKE", "NOC", "NOW", "NRG", "NSC", "NTAP", "NTRS",
    "NUE", "NVR", "NWS", "NWSA", "O", "OKE", "OMC", "ORCL", "OTIS", "OXY",
    "PANW", "PAYC", "PCG", "PEG", "PFE", "PFG", "PG", "PGR", "PH", "PHM",
    "PKG", "PLD", "PLTR", "PM", "PNC", "PNR", "PNW", "PODD", "POOL", "PPG",
    "PPL", "PRU", "PSA", "PSX", "PTC", "PWR", "RCL", "REG", "RF", "RJF",
    "RL", "RMD", "ROK", "ROL", "RSG", "RTX", "RVTY", "SBAC", "SCHW", "SHW",
    "SJM", "SLB", "SMCI", "SNA", "SO", "SOLV", "SPG", "SPGI", "SRE", "STE",
    "STLD", "STT", "STX", "STZ", "SW", "SWK", "SWKS", "SYF", "SYK", "SYY",
    "T", "TAP", "TDG", "TDY", "TECH", "TEL", "TER", "TFC", "TGT", "TJX",
    "TKO", "TMO", "TPR", "TRGP", "TRMB", "TROW", "TRV", "TSCO", "TSN", "TT",
    "TXT", "TYL", "UAL", "UBER", "UDR", "UHS", "ULTA", "UNH", "UNP", "UPS",
    "URI", "USB", "V", "VICI", "VLO", "VLTO", "VMC", "VRSN", "VTR", "VTRS",
    "VZ", "WAB", "WAT", "WEC", "WELL", "WFC", "WM", "WMB", "WMT", "WRB",
    "WSM", "WST", "WTW", "WY", "WYNN", "XOM", "XYL", "YUM", "ZBH", "ZBRA",
    "ZTS",
]


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for sym in items:
        clean = sym.strip().upper()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


FAST_UNIVERSE: list[str] = _dedupe(CORE_ETFS + NASDAQ_100)
FULL_UNIVERSE: list[str] = _dedupe(CORE_ETFS + NASDAQ_100 + SP500_ADDITIONAL)


def get_universe(mode: str = "full", extra_tickers: list[str] | None = None) -> list[str]:
    """Return deduplicated ticker list for 'fast' (~120) or 'full' (~510) scans."""
    base = FAST_UNIVERSE if mode == "fast" else FULL_UNIVERSE
    if extra_tickers:
        return _dedupe(extra_tickers + base)
    return list(base)
