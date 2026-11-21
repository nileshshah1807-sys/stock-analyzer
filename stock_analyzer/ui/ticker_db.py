"""Searchable ticker database built from the exchange symbol masters."""
from __future__ import annotations
import json
import os
import threading
from stock_analyzer.config import CACHE_DIR, _BUILTIN_US_ETFS
from stock_analyzer.logsetup import log
from stock_analyzer.sources import symbols
from stock_analyzer.sources.exchanges import load_symbol_master_cache, refresh_symbol_master
from stock_analyzer.theme import Theme
from stock_analyzer.utils import _pretty_company

class TickerDbMixin:
    """Searchable ticker database built from the exchange symbol masters."""
    # ---- AUTOCOMPLETE ----
    def _load_ticker_db(self):
        """Load ticker database from JSON cache, regenerate if missing."""
        self.ticker_db = {}
        db_path = os.path.join(CACHE_DIR, "ticker_db.json")
        # Always rebuild fresh to ensure all markets are included
        if os.path.exists(db_path):
            try:
                os.remove(db_path)
            except Exception:
                pass
        self._build_ticker_db()
        try:
            with open(db_path, "w", encoding="utf-8") as f:
                json.dump(self.ticker_db, f, ensure_ascii=False)
        except Exception:
            pass
        # Refresh the official NSE/BSE scrip masters in the background (24h TTL);
        # the ticker DB is swapped to the full exchange-wide lists when ready.
        threading.Thread(target=self._symbol_master_refresh_thread, daemon=True).start()
    def _build_ticker_db(self):
        """Build comprehensive ticker database."""
        db = {}
        # US STOCKS (comprehensive)
        _us = [
            # S&P 500
            "A", "AAL", "AAPL", "ABBV", "ABNB", "ABT", "ACGL", "ACN", "ADBE", "ADI", "ADM", "ADP", "ADSK", "AEE",
            "AEP", "AES", "AFL", "AIG", "AIZ", "AJG", "AKAM", "ALB", "ALGN", "ALL", "ALLE", "AMAT", "AMCR",
            "AMD", "AME", "AMGN", "AMP", "AMT", "AMZN", "ANET", "ANSS", "AON", "AOS", "APA", "APD", "APH",
            "APTV", "ARE", "ATO", "AVB", "AVGO", "AVY", "AWK", "AXON", "AXP", "AZO", "BA", "BAC", "BALL",
            "BAX", "BBY", "BDX", "BEN", "BF-B", "BG", "BIIB", "BK", "BKNG", "BKR", "BLDR", "BLK", "BMY",
            "BR", "BRK-B", "BRO", "BSX", "BWA", "BX", "BXP", "C", "CAG", "CAH", "CARR", "CAT", "CB", "CBOE",
            "CBRE", "CCI", "CCL", "CDNS", "CDW", "CE", "CEG", "CF", "CFG", "CHD", "CHRW", "CHTR", "CI",
            "CINF", "CL", "CLX", "CMA", "CMCSA", "CME", "CMG", "CMI", "CMS", "CNC", "CNP", "COF", "COO",
            "COP", "COR", "COST", "CPB", "CPRT", "CPT", "CRL", "CRM", "CSCO", "CSGP", "CSX", "CTAS", "CTLT",
            "CTRA", "CTSH", "CTVA", "CVS", "CVX", "CZR", "D", "DAL", "DAY", "DD", "DE", "DFS", "DG", "DGX",
            "DHI", "DHR", "DIS", "DLR", "DLTR", "DOC", "DOV", "DOW", "DPZ", "DRI", "DTE", "DUK", "DVA",
            "DVN", "DXCM", "EA", "EBAY", "ECL", "ED", "EFX", "EIX", "EL", "ELV", "EMN", "EMR", "ENPH",
            "EOG", "EPAM", "EQIX", "EQR", "EQT", "ES", "ESS", "ETN", "ETR", "ETSY", "EVRG", "EW", "EXC",
            "EXPD", "EXPE", "EXR", "F", "FANG", "FAST", "FCX", "FDS", "FDX", "FE", "FFIV", "FI", "FICO",
            "FIS", "FITB", "FMC", "FOX", "FOXA", "FRT", "FSLR", "FTNT", "FTV", "GD", "GDDY", "GE", "GEN",
            "GEV", "GILD", "GIS", "GL", "GLW", "GM", "GNRC", "GOOG", "GOOGL", "GPC", "GPN", "GRMN", "GS",
            "GWW", "HAL", "HAS", "HBAN", "HCA", "HD", "HES", "HIG", "HII", "HLT", "HOLX", "HON", "HPE",
            "HPQ", "HRL", "HSIC", "HST", "HSY", "HUBB", "HUM", "HWM", "IBM", "ICE", "IDXX", "IEX", "IFF",
            "INCY", "INTC", "INTU", "INVH", "IP", "IPG", "IQV", "IR", "IRM", "ISRG", "IT", "ITW", "IVZ",
            "J", "JBHT", "JBL", "JCI", "JKHY", "JNJ", "JNPR", "JPM", "K", "KDP", "KEY", "KEYS", "KHC",
            "KIM", "KLAC", "KMB", "KMI", "KMX", "KO", "KR", "KVUE", "L", "LDOS", "LEN", "LH", "LHX",
            "LIN", "LKQ", "LLY", "LMT", "LNT", "LOW", "LRCX", "LULU", "LUV", "LVS", "LW", "LYB", "LYV",
            "MA", "MAA", "MAR", "MAS", "MCD", "MCHP", "MCK", "MCO", "MDLZ", "MDT", "MET", "META", "MGM",
            "MHK", "MKC", "MKTX", "MLM", "MMC", "MMM", "MNST", "MO", "MOH", "MOS", "MPC", "MPWR", "MRK",
            "MRNA", "MRO", "MS", "MSCI", "MSFT", "MSI", "MTB", "MTCH", "MTD", "MU", "NCLH", "NDAQ", "NDSN",
            "NEE", "NEM", "NFLX", "NI", "NKE", "NOC", "NOW", "NRG", "NSC", "NTAP", "NTRS", "NUE", "NVDA",
            "NVR", "NWSA", "NXPI", "O", "ODFL", "OKE", "OMC", "ON", "ORCL", "ORLY", "OTIS", "OXY", "PANW",
            "PAYC", "PAYX", "PCAR", "PCG", "PEG", "PEP", "PFE", "PFG", "PG", "PGR", "PH", "PHM", "PKG",
            "PLD", "PM", "PNC", "PNR", "PNW", "PODD", "POOL", "PPG", "PPL", "PRU", "PSA", "PSX", "PTC",
            "PWR", "QCOM", "QRVO", "RCL", "REG", "REGN", "RF", "RHI", "RJF", "RL", "RMD", "ROK", "ROL",
            "ROP", "ROST", "RSG", "RTX", "RVTY", "SBAC", "SBUX", "SCHW", "SHW", "SJM", "SLB", "SMCI",
            "SNA", "SNPS", "SO", "SPG", "SPGI", "SRE", "STE", "STLD", "STT", "STX", "STZ", "SW", "SWK",
            "SWKS", "SYF", "SYK", "SYY", "T", "TAP", "TDG", "TDY", "TECH", "TEL", "TER", "TFC", "TFX",
            "TGT", "TJX", "TMO", "TMUS", "TPR", "TRGP", "TRMB", "TROW", "TRV", "TSCO", "TSLA", "TSN",
            "TT", "TTWO", "TXN", "TXT", "TYL", "UAL", "UBER", "UDR", "UHS", "ULTA", "UNH", "UNP", "UPS",
            "URI", "USB", "V", "VICI", "VLO", "VLTO", "VMC", "VRSK", "VRSN", "VRTX", "VTR", "VZ", "WAB",
            "WAT", "WBA", "WBD", "WDAY", "WDC", "WEC", "WELL", "WFC", "WHR", "WM", "WMB", "WMT", "WRB",
            "WST", "WTW", "WY", "WYNN", "XEL", "XOM", "XRAY", "XYL", "YUM", "ZBH", "ZBRA", "ZTS",
            # Extra mid-caps / popular
            "DOCU", "DKNG", "ZM", "PTON", "CHWY", "BYND", "ROKU", "FSLY", "TWLO", "OKTA", "ZS",
            "CRWD", "SNOW", "DDOG", "MDB", "ESTC", "SPLK", "HUBS", "TEAM", "BILL", "DASH",
            "AFRM", "APP", "ARM", "ASTS", "BITF", "CIFR", "CLSK", "COIN", "CVNA",
            "DUOL", "ELF", "GBTC", "GME", "HIMS", "HOOD", "HUT", "IONQ", "IREN",
            "JOBY", "LCID", "LUNR", "MARA", "MSTR", "NBIS", "NU", "PLTR", "QBTS", "QSI", "QS",
            "RBLX", "RDDT", "RDW", "RGTI", "RIVN", "RKLB", "S", "SMR", "SOFI", "SOUN",
            "TEM", "TOST", "U", "VKTX", "WULF",
            # ----- Extended US universe (added for broader Top-20 scan) -----
            "BABA", "JD", "PDD", "BIDU", "NIO", "XPEV", "LI", "TME", "BILI", "FUTU", "ZTO", "VNET", "IQ", "WB",
            "TIGR", "YMM", "ATHM", "DADA", "TCOM", "HTHT", "EDU", "TAL", "BZ", "KC", "GDS", "SONY", "TM", "HMC",
            "DEO", "ABEV", "BUD", "BTI", "RIO", "BHP", "VALE", "PBR", "TEVA", "NVS", "AZN", "GSK", "UL", "SHEL",
            "BP", "TSM", "SAP", "NVO", "SEDG", "PLUG", "BE", "STEM", "RUN", "FCEL", "BLDP", "CHPT", "EVGO", "WBX",
            "ICLN", "TAN", "OG", "CRC", "MTDR", "NOG", "SM", "RRC", "SWN", "CNX", "MUR", "ENTG", "MKSI", "ACMR",
            "SIMO", "DIOD", "LASR", "AMBA", "LSCC", "SITM", "ALGM", "CRUS", "POWI", "WATT", "NAVB", "HIMX", "FIVN", "FRSH",
            "GTLB", "INST", "KVYO", "PD", "QTWO", "RAMP", "RDWR", "RSKD", "SAIL", "SEMR", "SLAB", "SPSC", "SSNC", "STNE",
            "TENB", "TTD", "VRNT", "VRNS", "WIX", "WK", "YOU", "ZEN", "ZETA", "ZUO", "SMAR", "CALX", "BAND", "DOCN",
            "COOP", "EGBN", "FIBK", "GBCI", "HOMB", "PB", "PNFP", "SFNC", "SSB", "UMBF", "WBS", "BPOP", "OZK", "IBKR",
            "EWBC", "CFR", "ALNY", "ARWR", "BMRN", "CRSP", "EXAS", "FOLD", "HALO", "IONS", "IRWD", "LGND", "MYGN", "NBIX",
            "NVCR", "PCVX", "RPRX", "SGMO", "SRPT", "TWST", "XENE", "XLRN", "RARE", "PTCT", "INSP", "MEDP", "NVTA", "GH",
            "TDOC", "ANF", "BKE", "BOOT", "BURL", "CPRI", "DECK", "DLTH", "FL", "GPS", "LEVI", "PVH", "SCVL", "SFIX",
            "SIG", "TPIC", "URBN", "VFC", "BIRK", "ONON", "DKS", "AEIS", "AIT", "AVAV", "BWXT", "CECO", "CLH", "CW",
            "DCI", "EME", "ENS", "FIX", "FLS", "FSS", "FTI", "GFF", "GTES", "HEI", "ITT", "KAI", "KBR", "KEX",
            "KNX", "MATX", "MIDD", "NVT", "ORI", "PCTY", "PRIM", "RBC", "REZI", "SAIA", "SCS", "SPXC", "SWI", "TEX",
            "TMHC", "TTMI", "UFPI", "VMI", "WCC", "WERN", "XPO", "DRS", "DXP", "ADC", "CUBE", "EGP", "EPR", "KRC",
            "NLY", "PINE", "PK", "REXR", "SBRA", "SLG", "STAG", "TRNO", "WPC", "SPY", "QQQ", "QQQM", "IWM", "DIA",
            "VOO", "IVV", "VTI", "VEA", "VWO", "AGG", "BND", "TLT", "HYG", "LQD", "EEM", "EFA", "GLD", "SLV",
            "USO", "XLF", "XLK", "XLE", "XLV", "XLI", "XLP", "XLU", "XLB", "XLRE", "XLC", "ARKK", "KWEB", "GDX",
            "GDXJ", "IEMG", "SCHD", "VGT", "VNQ", "XBI", "ITB", "KRE", "SMH", "SOXX", "URA", "LIT", "REMX", "CIBR",
            "HACK", "SKYY", "BOTZ", "ROBO", "DRIV", "XOP", "KIE", "ITA", "JETS", "IYT", "FDN", "IGV", "RSP", "SPLV",
            "USMV", "MTUM", "QUAL", "DVY", "VYM", "VIG", "NOBL", "PFF", "JEPI", "JEPQ", "SCHG", "VUG",
        ]
        for t in sorted(set(_us)):
            db[t] = {"name": t, "region": "US", "exchange": "NYSE/NASDAQ"}
        # INDIA STOCKS
        _in_nse = [
            "20MICRONS", "3MINDIA", "3PLAND", "5PAISA", "63MOONS", "A2ZINFRA", "AARTIIND",
            "AARTIPHARM", "AARTISURF", "AARVEEDEN", "AARVI", "AAVAS", "ABAN", "ABB", "ABBOTINDIA",
            "ABCAPITAL", "ABFRL", "ABMINTLLTD", "ABSLAMC", "ACC", "ACCELYA", "ACE", "ACEINTEG",
            "ACI", "ACL", "ADANIENT", "ADANIGREEN", "ADANIPORTS", "ADANIPOWER", "ADANITRANS",
            "ADFFOODS", "ADORWELD", "ADROITINFO", "ADSL", "ADVANIHOTR", "ADVENZYMES",
            "AEGISLOG", "AEGISCHEM", "AEROFLEX", "AETHER", "AFFLE", "AGARIND", "AGI", "AGSTRA",
            "AHLADA", "AHLUCONT", "AIAENG", "AIRAN", "AIROLAM", "AJANTPHARM", "AJMERA", "AKASH",
            "AKG", "AKI", "AKSHAR", "AKSHOPTFBR", "AKZOINDIA", "ALANKIT", "ALBERTDAVD",
            "ALEMBICLTD", "ALICON", "ALKEM", "ALKYLAMINE", "ALLCARGO", "ALLDIGI", "ALLSEC",
            "ALMONDZ", "ALOKINDS", "ALPA", "ALPHAGEO", "ALPSINDUS", "AMARAJABAT", "AMBER",
            "AMBICAAGAR", "AMBIKCO", "AMBUJACEM", "AMIABLE", "AMIORG", "AMJLAND", "AMNPLST",
            "AMRUTANJAN", "ANANDRATHI", "ANANTRAJ", "ANDHRAPAP", "ANDHRSUGAR", "ANGELONE",
            "ANIKINDS", "ANKITMETAL", "ANMOL", "ANSALAPI", "ANTGRAPHIC", "ANUP", "ANURAS",
            "APARINDS", "APCL", "APCOTEXIND", "APEX", "APLAPOLLO", "APLLTD", "APOLLO",
            "APOLLOHOSP", "APOLLOPIPE", "APOLLOTYRE", "APOLSINHOT", "APTECHT", "APTUS",
            "ARCHIDPLY", "ARCHIES", "ARENTERP", "ARIES", "ARIHANTACA", "ARIHANTCAP",
            "ARIHANTSUP", "ARMANFIN", "AROGRANITE", "ARROWGREEN", "ARSHIYA", "ARSSINFRA",
            "ARTEMISMED", "ARTNIRMAN", "ARVEE", "ARVIND", "ARVINDFASN", "ARVSMART",
            "ASAHIINDIA", "ASAHISONG", "ASAL", "ASALCBR", "ASHAPURMIN", "ASHIANA", "ASHIMASYN",
            "ASHOKA", "ASHOKLEY", "ASIANENE", "ASIANHOTNR", "ASIANPAINT", "ASIANTILES",
            "ASKAUTOLTD", "ASMS", "ASPINWALL", "ASTEC", "ASTERDM", "ASTRAL", "ASTRAMICRO",
            "ASTRAZEN", "ASTRON", "ASYLUM", "ATALREAL", "ATAM", "ATFL", "ATGL", "ATL", "ATLANTAA",
            "ATUL", "ATULAUTO", "AUBANK", "AURDIS", "AUROPHARMA", "AURUM", "AUSOMENT",
            "AUTOAXLES", "AUTOIND", "AVADHSUGAR", "AVALON", "AVANTEL", "AVANTIFEED", "AVG",
            "AVONMORE", "AVROIND", "AVTNPL", "AWL", "AXISBANK", "AXISGOLD", "AXITA",
            "AYMSYNTEX", "BABAFP", "BAFNAPH", "BAGFILMS", "BAIDFIN", "BAJAJ-AUTO",
            "BAJAJCON", "BAJAJELEC", "BAJAJFINSV", "BAJAJHCARE", "BAJAJHLDNG", "BAJAJIND",
            "BAJAJST", "BAJEL", "BAJFINANCE", "BALAJITELE", "BALAMINES", "BALKRISHNA",
            "BALKRISIND", "BALLARPUR", "BALMLAWRIE", "BALPHARMA", "BALRAMCHIN", "BANARBEADS",
            "BANARISUG", "BANDHANBNK", "BANG", "BANKA", "BANKBARODA", "BANKINDIA",
            "BANSWRAS", "BARBEQUE", "BASF", "BASML", "BATAINDIA", "BAYERCROP", "BBL",
            "BBOX", "BBTC", "BCG", "BCLIND", "BCONCEPTS", "BDL", "BEARDSELL", "BECTORFOOD",
            "BEDMUTHA", "BEL", "BEML", "BEPL", "BERGEPAINT", "BESTAGRO", "BFINVEST",
            "BFUTILITIE", "BGRENERGY", "BHAGCHEM", "BHAGERIA", "BHAGYANGR", "BHANDARI",
            "BHARATFORG", "BHARATGEAR", "BHARATRAS", "BHARATWIRE", "BHARTIARTL", "BHARTIHEXA",
            "BHEL", "BIGBLOC", "BIKAJI", "BIKEWO", "BIL", "BINANIIND", "BIOCON",
            "BIOFILCHEM", "BIRET", "BIRLACABLE", "BIRLACORPN", "BIRLAMONEY", "BKMINDST",
            "BLAL", "BLISSGVS", "BLKASHYAP", "BLS", "BLSE", "BLUECHIP", "BLUEDART",
            "BLUEJET", "BLUESTARCO", "BODALCHEM", "BOMBCYCL", "BOMDYEING", "BOROLTD",
            "BORORENEW", "BOSCHLTD", "BPCL", "BPL", "BRIGADE", "BRIGHT", "BRITANNIA",
            "BRNL", "BROOKS", "BSE", "BSHSL", "BSL", "BSOFT", "BURNPUR", "BUTTERFLY",
            "BVCL", "BYKE", "CALSOFT", "CAMLINFINE", "CAMPUS", "CAMS", "CANBK",
            "CANFINHOME", "CANTABIL", "CAPACITE", "CAPITALSFB", "CAPLIPOINT", "CAPTRUST",
            "CARBORUNIV", "CAREERP", "CARERATING", "CARTRADE", "CARYSIL", "CASTROLIND",
            "CBB", "CCCL", "CCL", "CDSL", "CEATLTD", "CEIGALL", "CELEBRITY", "CELLO",
            "CENTENKA", "CENTRALBK", "CENTRUM", "CENTUM", "CENTURYPLY", "CENTURYTEX",
            "CERA", "CEREBRAINT", "CESC", "CGCL", "CGPOWER", "CHALET", "CHAMBLFERT",
            "CHAVDA", "CHEMBOND", "CHEMCON", "CHEMFAB", "CHEMPLASTS", "CHENNPETRO",
            "CHETTINAD", "CHOLAHLDNG", "CHOLAFIN", "CHROMATIC", "CIGNITITEC", "CINELINE",
            "CIPLA", "CLEAN", "CLEDUCATE", "CLNINDIA", "CLSEL", "CMICABLES", "CMSINFO",
            "COALINDIA", "COASTCORP", "COCHINSHIP", "COFFEEEDAY", "COFORGE", "COLPAL",
            "COMPUSOFT", "COMSYN", "CONCOR", "CONCORDBIO", "CONSOFINVT",
            "CONTROLPR", "CORDSCABLE", "COROMANDEL", "COSMOFIRST", "COUNCODOS", "CRAFTSMAN",
            "CREATIVE", "CREDITACC", "CREST", "CRISIL", "CROMPTON", "CSBBANK", "CSLFINANCE",
            "CTE", "CUB", "CUBEXTUB", "CUMMINSIND", "CYBERMEDIA", "CYBERTECH", "CYIENT",
            "DAAWAT", "DABUR", "DALBHARAT", "DAMODARIND", "DANGEE", "DATAMATICS",
            "DATAPATTNS", "DAVANGERE", "DBCORP", "DBL", "DBOL", "DBREALTY", "DCAL",
            "DCBBANK", "DCI", "DCM", "DCMFINSERV", "DCMNVL", "DCMSHRIRAM", "DCW",
            "DCXINDIA", "DECCANCE", "DEEDEV", "DEEPAKFERT", "DEEPAKNTR", "DEEPINDS",
            "DELHIVERY", "DELPHIFX", "DELTACORP", "DELTAMAGNT", "DEN", "DENORA",
            "DEVIT", "DEVYANI", "DHAMPURSUG", "DHANBANK", "DHANI", "DHANUKA", "DHARMAJ",
            "DHRUV", "DHUNINV", "DIACABS", "DIAMINESQ", "DIAMONDYD", "DICIND", "DIGIDRIVE",
            "DIGISPICE", "DIGJAMLMTD", "DIL", "DISHTV", "DIVGIITTS", "DIVISLAB",
            "DIXON", "DLF", "DLINKINDIA", "DMART", "DMCC", "DODLA", "DOLATALGO",
            "DOLLAR", "DOMS", "DONEAR", "DPABHUSHAN", "DPSCLTD", "DPWIRES", "DRCSYSTEMS",
            "DREAMFOLKS", "DREDGECORP", "DRREDDY", "DSSL", "DTIL", "DUCOL", "DUGLOBAL",
            "DVL", "DWARKESH", "DYCL", "DYNAMIC", "DYNAVISION", "E2E",
            "EASEMYTRIP", "EASTSILK", "EBANK", "ECLERX", "ECOSMOBL", "EDELWEISS",
            "EDUCOMP", "EICHERMOT", "EIDPARRY", "EIHOTEL", "EIMCOELECO", "EKC",
            "ELDEHSG", "ELECON", "ELECTCAST", "ELECTHERM", "ELGIEQUIP", "ELGIRUBCO",
            "ELIN", "EMAMILTD", "EMAMIPAP", "EMBASSY", "EMIL", "EMKAY", "EMKAYTOOLS",
            "EMMBI", "EMSLIMITED", "EMUDHRA", "ENDURANCE", "ENERGYDEV", "ENGINERSIN",
            "ENIL", "ENTERO", "EPACK", "EPIGRAL", "EPL", "EQUIPPP", "EQUITASBNK",
            "ERIS", "EROSMEDIA", "ESABINDIA", "ESCORTS", "ESFL", "ESSARSHPNG",
            "ESSENTIA", "ESTER", "ETHOSLTD", "EUROTEXIND", "EVEREADY", "EVERESTIND",
            "EXCEL", "EXCELINDUS", "EXCIDE", "EXIDEIND", "EXPLEOSOL", "EXICOM",
            "FACT", "FAIRCHEMOR", "FAZE3Q", "FCL", "FCSSOFT", "FDC",
            "FEDDERELEC", "FEDERALBNK", "FELIX", "FIBERWEB", "FIEMIND", "FILATEX",
            "FINCABLES", "FINEORG", "FINOPB", "FINPIPE", "FIVESTAR", "FLFL",
            "FLUOROCHEM", "FMGOETZE", "FOCUS", "FOODSIN", "FORCEMOT", "FORTIS",
            "FOSECOIND", "FOURTHDIM", "FRETAIL", "FROG", "FSL", "FUSION",
            "GABRIEL", "GAEL", "GAIL", "GALAPREC", "GALAXYSURF", "GALLANTT",
            "GANDHAR", "GANDHITUBE", "GANECOS", "GANESHBE", "GANESHHOUC",
            "GANGAFORGE", "GANGESSECU", "GARFIBRES", "GATEWAY", "GATI", "GAYAHWS",
            "GAYAPROJ", "GDL", "GEECEE", "GEKAYWIRE", "GENCON", "GENESYS",
            "GENPHARMA", "GENSOL", "GENUSPAPER", "GENUSPOWER", "GEOJITFSL",
            "GFLLIMITED", "GHCL", "GICHSGFIN", "GICRE", "GILLANDERS",
            "GILLETTE", "GINNIFILA", "GIPCL", "GISOLUTION", "GKWLIMITED", "GLAND",
            "GLAXO", "GLENMARK", "GLFL", "GLOBAL", "GLOBALVECT", "GLOBUSSPR",
            "GLOSTERLTD", "GLS", "GMBREW", "GMDCLTD", "GMMPFAUDLR", "GMRINFRA",
            "GNA", "GNFC", "GOACARBON", "GOCLCORP", "GODAVARIB", "GODFRYPHLP",
            "GODHA", "GODREJAGRO", "GODREJCP", "GODREJIND", "GODREJPROP",
            "GOKEX", "GOKUL", "GOKULAGRO", "GOLDENCREST", "GOLDENTOBC", "GOLDIAM",
            "GOLDTECH", "GOODLUCK", "GOPALSNACKS", "GORANIIN", "GOVIND", "GPL",
            "GPPL", "GPTINFRA", "GRANULES", "GRAPHISAD", "GRAPHITE", "GRASIM",
            "GRAUWEIL", "GRAVITA", "GREAVESCOT", "GREENLAM", "GREENPANEL",
            "GREENPLY", "GREENPOWER", "GRETEX", "GRINDWELL", "GRINFRA", "GRMOVER",
            "GRNLTD", "GRSE", "GRWRHITECH", "GSFC", "GSLSU", "GSPL", "GSS",
            "GTL", "GTLINFRA", "GTNINDS", "GTNTEX", "GTPL", "GUFICBIO",
            "GUJALKALI", "GUJAPOLLO", "GUJGASLTD", "GUJRAFFIA", "GULFOILLUB",
            "GULFPETRO", "GULPOLY", "GVPTECH", "HAL", "HAPPSTMINDS", "HARDWYN",
            "HARIOMPIPE", "HARRMALAYA", "HARSHA", "HATHWAY", "HATSUN", "HAVELLS",
            "HAVISHA", "HBLPOWER", "HBSL", "HCC", "HCG", "HCLTECH", "HDFCAMC",
            "HDFCBANK", "HDFCLIFE", "HDIL", "HEALTHY", "HECPROJECT", "HEG",
            "HEIDELBERG", "HEMIPROP", "HERANBA", "HERCULES", "HERITGFOOD",
            "HEROMOTOCO", "HESTERBIO", "HEUBACHIND", "HEXATRADEX", "HFCL",
            "HGINFRA", "HGS", "HIKAL", "HIL", "HILTON", "HIMATSEIDE",
            "HINDALCO", "HINDCOMPOS", "HINDCOPPER", "HINDMOTOR", "HINDOILEXP",
            "HINDPETRO", "HINDUNILVR", "HINDWAREAP", "HINDZINC", "HIRECT",
            "HISARMETAL", "HITECH", "HITECHCORP", "HITECHGEAR", "HLEGLAS",
            "HLVLTD", "HMAAGRO", "HMT", "HMVL", "HNDFDS", "HOMEFIRST",
            "HONASA", "HONAUT", "HONDAPOWER", "HOVS", "HPAL", "HPIL",
            "HPL", "HSCL", "HSIL", "HTMEDIA", "HUBTOWN", "HUDCO", "HUHTAMAKI",
            "HYPERSOFT", "IBLFL", "IBREALEST", "IBULHSGFIN", "ICEMAKE", "ICICIBANK",
            "ICICIGI", "ICICIPRULI", "ICIL", "ICRA", "IDBI", "IDEA", "IDEAFORGE",
            "IDFC", "IDFCFIRSTB", "IEX", "IFBAGRO", "IFBIND", "IFCI", "IFGLEXPOR",
            "IGARASHI", "IGL", "IGPL", "IIFL", "IIFLSEC", "IITL", "IKIO",
            "IL&FSENGG", "IL&FSTRANS", "IMAGICAA", "IMFA", "IMPAL", "IMPEXFERRO",
            "INCREDIBLE", "INDBANK", "INDHOTEL", "INDIACEM", "INDIAGLYCO",
            "INDIAMART", "INDIANB", "INDIANCARD", "INDIANHUME", "INDIASHLTR",
            "INDIGO", "INDIGRID", "INDNIPPON", "INDOAMIN", "INDOBORAX", "INDOCO",
            "INDORAMA", "INDOSTAR", "INDOTECH", "INDOTHAI", "INDOWIND", "INDRAMEDCO",
            "INDUSINDBK", "INDUSIND", "INDUSTOWER", "INEOSSTYRO", "INFIBEAM",
            "INFINIUM", "INFOBEAN", "INFOMEDIA", "INFOSYS", "INFY", "INNOVACAP",
            "INNOVANA", "INOXGREEN", "INOXINDIA", "INOXWIND", "INSECTICID",
            "INSPIRISYS", "INTELLECT", "INTENTECH", "INTERARCH", "INTLCONV",
            "INVENTURE", "IOB", "IOC", "IOLCP", "IONEXCHANG", "IPCALAB",
            "IPL", "IRB", "IRCON", "IRCTC", "IREDA", "IRFC", "IRIS",
            "IRMENERGY", "ISEC", "ISFT", "ISMTLTD", "ITC", "ITDC", "ITDCEM",
            "ITI", "IVC", "IVP", "IWEL", "IZMO", "J&KBANK", "JAGRAN",
            "JAGSNPHARM", "JAIBALAJI", "JAICORPLTD", "JAKHARIA", "JAMNAAUTO",
            "JASH", "JAYAGROGN", "JAYBARMARU", "JAYNECOIND", "JAYSREETEA", "JBCHEPHARM",
            "JBMA", "JCHAC", "JETKNIT", "JETFREIGHT", "JHS", "JINDALPHOT",
            "JINDALPOLY", "JINDALSAW", "JINDALSTEL", "JINDRILL", "JINDWORLD",
            "JIOFIN", "JISLDVREQS", "JISLJALEQS", "JITFINFRA", "JKCEMENT",
            "JKIL", "JKLAKSHMI", "JKPAPER", "JKTYRE", "JLHL", "JMA", "JMFINANCIL",
            "JNKINDIA", "JOCIL", "JPASSOCIAT", "JPINFRATEC", "JPOLYINVST",
            "JPPOWER", "JSL", "JSWENERGY", "JSWHL", "JSWINFRA", "JSWSTEEL",
            "JTEKTINDIA", "JTLIND", "JUBLFOOD", "JUBLINGREA", "JUBLPHARMA",
            "JUNIPER", "JUSTDIAL", "JWL", "JYOTHYLAB", "JYOTICNC", "JYOTISTRUC",
            "KABRAEXTRU", "KAJARIACER", "KAKATCEM", "KALAMANDIR", "KALYANI",
            "KALYANKJIL", "KAMATHOTEL", "KAMDHENU", "KAMOPAINTS", "KANANIIND",
            "KANORICHEM", "KANPRPLA", "KANSAINER", "KAPSTON", "KARMAENG",
            "KARURVYSYA", "KAUSHALYA", "KAVVERITEL", "KAYA", "KAYNES",
            "KBCGLOBAL", "KCP", "KCPSUGIND", "KDDL", "KEC", "KECL",
            "KEEPLEARN", "KEI", "KELLTONTEC", "KENNAMET", "KERNEX", "KESORAMIND",
            "KEYFINSERV", "KFINTECH", "KHADIM", "KHAICHEM", "KHANDSE",
            "KICL", "KILITCH", "KIMS", "KINGFA", "KIOCL", "KIRIINDUS",
            "KIRLOSBROS", "KIRLOSENG", "KIRLOSIND", "KIRLPNU", "KITEX", "KKCL",
            "KMSUGAR", "KNAGRI", "KNRCON", "KOKUYOCMLN", "KOLTEPATIL",
            "KOPRAN", "KOTAKBANK", "KOTYARK", "KPIGREEN", "KPIL", "KPITTECH",
            "KPRMILL", "KRBL", "KREBSBIO", "KRIDHANINF", "KRISHANA",
            "KRITI", "KRITIKA", "KRSNAA", "KRYSTAL", "KSB", "KSCL",
            "KSHITIJPOL", "KSL", "KSOLVES", "KTKBANK", "KTL", "KUANTUM",
            "L&TFH", "LAGNAM", "LAKPRE", "LALPATHLAB", "LAMBODHARA", "LANCER",
            "LANDMARK", "LAOPALA", "LASA", "LATENTVIEW", "LAURUSLABS", "LAXMIMACH",
            "LEMONTREE", "LGBBROSLTD", "LGBFORGE", "LGHL", "LIBAS", "LIBERTSHOE",
            "LICHSGFIN", "LICI", "LIKHITHA", "LINC", "LINCOLN", "LINDEINDIA",
            "LLOYDSENGG", "LODHA", "LOKESHMACH", "LOTUSEYE", "LOVABLE", "LOYAL",
            "LPDC", "LT", "LTF", "LTIM", "LTTS", "LUMAXIND", "LUMAXTECH",
            "LUPIN", "LUXIND", "LYKALABS", "LYPSAGEMS", "M&M", "M&MFIN",
            "MAANALU", "MACOBSTECH", "MACPOWER", "MADHAV", "MADHUCON",
            "MADRASFERT", "MAGADSUGAR", "MAGNUM", "MAHABANK", "MAHAPEXLTD",
            "MAHASTEEL", "MAHESHWARI", "MAHICKRA", "MAHINDCIE", "MAHKTECH",
            "MAHLIFE", "MAHLOG", "MAHSCOOTER", "MAITHANALL", "MAITREYA",
            "MAJESCO", "MALLCOM", "MALUPAPER", "MANAKALUCO", "MANAKSIA",
            "MANAKSTEEL", "MANALIPETC", "MANAPPURAM", "MANCREDIT", "MANGALAM",
            "MANGCHEFER", "MANGLMCEM", "MANINDS", "MANINFRA", "MANKIND",
            "MANOMAY", "MANORAMA", "MANORG", "MANUGRAPH", "MANYAVAR",
            "MAPMYINDIA", "MARALOVER", "MARATHON", "MARCO", "MARICO",
            "MARINE", "MARKSANS", "MARPOL", "MARSHALL", "MARUTI", "MASFIN",
            "MASKINVEST", "MASTEK", "MATRIMONY", "MAWANASUG", "MAXESTATES",
            "MAXHEALTH", "MAXIND", "MAYURUNIQ", "MAZDOCK", "MBAPL", "MBECL",
            "MBLINFRA", "MCDOWELL-N", "MCLEODRUSS", "MCON", "MEGASOFT", "MEGASTAR",
            "MELSTAR", "MENONBE", "MEP", "METALFORGE", "METROBRAND", "METROPOLIS",
            "MFL", "MFSL", "MGEL", "MGL", "MHLXMIRU", "MICEL", "MIDHANI",
            "MILTON", "MINDACORP", "MINDSPACE", "MINDTECK", "MINDTREE", "MIRCELECTR",
            "MIRZAINT", "MITCON", "MITTAL", "MKPL", "MMFL", "MMP",
            "MMTC", "MODIRUBBER", "MODISNME", "MOHITIND", "MOIL", "MOKSH",
            "MOL", "MOLDTECH", "MOLDTKPAC", "MONARCH", "MONTEARLO", "MORARJEE",
            "MOREPENLAB", "MOTHERSON", "MOTILALOFS", "MPHASIS", "MPSLTD", "MRF",
            "MRO-TEK", "MRPL", "MSPL", "MSTCLTD", "MSUMI", "MTARTECH",
            "MTEDUCARE", "MTNL", "MUKANDLTD", "MUKKA", "MUKTAARTS", "MUNJALAU",
            "MUNJALSHOW", "MURUDCERA", "MUTHOOTFIN", "MUTHOOTMF", "NACLIND",
            "NAGAFERT", "NAGREEKEXP", "NAHARCAP", "NAHARINDUS", "NAHARPOLY",
            "NAHARSPING", "NAM-INDIA", "NARMADA", "NATHBIOGEN", "NATIONALUM",
            "NATNLSTEEL", "NAUKRI", "NAVA", "NAVINFLUOR", "NAVKARCORP",
            "NAVNETEDUL", "NBCC", "NBIFIN", "NCC", "NCLIND", "NDGL",
            "NDL", "NDRAUTO", "NDTV", "NECCLTD", "NECLIFE", "NELCAST",
            "NELCO", "NEOGEN", "NESCO", "NESTLEIND", "NETWEB", "NETWORK18",
            "NEULANDLAB", "NEWGEN", "NEXTMEDIA", "NFL", "NH", "NHPC",
            "NIACL", "NIBL", "NICCOPAR", "NIDAN", "NIITLTD", "NILA",
            "NILKAMAL", "NIPPOBATRY", "NIRAJ", "NIRMAN", "NITCO", "NITINSPIN",
            "NITIRAJ", "NKIND", "NLCINDIA", "NMDC", "NOCIL", "NOIDATOLL",
            "NORTHARC", "NOVAAGRI", "NPST", "NRAIL", "NRBBEARING", "NSIL",
            "NSLNISP", "NTPC", "NUCLEUS", "NURECA", "NUVAMA", "NUVOCO",
            "NXT-INFRA", "NYKAA", "OBEROIRLTY", "OCCL", "OFSS", "OIL",
            "OLECTRA", "OMAXAUTO", "OMAXE", "OMINFRAL", "ONELIFECAP",
            "ONEPOINT", "ONGC", "ONMOBILE", "ONWARDTEC", "OPTOCIRCUI",
            "ORBTEXP", "ORDTEL", "ORIANA", "ORICONENT", "ORIENTABRA",
            "ORIENTALTL", "ORIENTBELL", "ORIENTCEM", "ORIENTELEC", "ORIENTHOT",
            "ORIENTLTD", "ORIENTPPR", "ORISSAMINE", "ORTEL", "ORTINLAB",
            "OSIAHYPER", "OSWALAGRO", "OSWALGREEN", "OSWALSEEDS", "PAGEIND",
            "PAISALO", "PALREDTEC", "PANACEABIO", "PANAMAPET", "PANSARI",
            "PAR", "PARACABLES", "PARADEEP", "PARAGMILK", "PARAS",
            "PARKHOTELS", "PARSVNATH", "PASUPTAC", "PATANJALI", "PATELENG",
            "PATINTLOG", "PAVNAIND", "PAYTM", "PCBL", "PCJEWELLER",
            "PDMJEPAPER", "PDSL", "PEARLPOLY", "PEL", "PENIND", "PENINLAND",
            "PENTAGON", "PERFECT", "PERSISTENT", "PETRONET", "PFC", "PFIZER",
            "PFOCUS", "PGEL", "PGHH", "PGHL", "PILANIINVS", "PILITA",
            "PIONEEREMB", "PITTIENG", "PIXTRANS", "PKTEA", "PLASTIBLEN",
            "PLATIND", "PLAYMAR", "PNB", "PNBGILTS", "PNBHOUSING",
            "PNC", "PNCINFRA", "POKARNA", "POLICYBZR", "POLYCAB",
            "POLYMED", "POLYPLEX", "PONNIERODE", "POONAWALLA", "POWERGRID",
            "POWERINDIA", "POWERMECH", "PPAP", "PRADEEP", "PRAENG",
            "PRAJIND", "PRAKASH", "PRAKASHSTL", "PRATIKPAN", "PRECAM",
            "PRECWIRE", "PREMIEXPLN", "PREMIER", "PREMIERPOL", "PRESSMN",
            "PRESTIGE", "PRICOLLTD", "PRIMEFOCUS", "PRINCEPIPE", "PRITI",
            "PRIVISCL", "PROZONER", "PRSMJOHNSN", "PRUDENT", "PSB",
            "PSP", "PSPPROJECT", "PTC", "PTL", "PUNJABCHEM",
            "PURVA", "PVP", "PVRINOX", "QUESS", "QUICKHEAL",
            "RACE", "RADAAN", "RADHIKAJWE", "RADIANTCMS", "RADICO",
            "RADIOCITY", "RAILTEL", "RAIN", "RAINBOW", "RAJESHEXPO",
            "RAJNANDINI", "RAJOIL", "RAJRATAN", "RAJRAYON", "RAJSREESUG",
            "RAJTV", "RALLIS", "RAMANEWS", "RAMASTEEL", "RAMCOCEM",
            "RAMCOIND", "RAMCOSYS", "RAMKY", "RAMRAT", "RANASUG",
            "RANEENGINE", "RANEHOLDIN", "RATEGAIN", "RATNAMANI", "RATNAVEER",
            "RAYMOND", "RBA", "RBL", "RBLBANK", "RCF", "RCOM",
            "RECLTD", "REDINGTON", "REDTAPE", "REFEX", "REGENCERAM",
            "RELAXO", "RELCHEMQ", "RELIANCE", "RELIGARE", "RELINFRA",
            "REMSONSIND", "RENUKA", "REPCOHOME", "REPL", "REPRO",
            "RESPONIND", "RETAIL", "REVATHI", "RGL", "RHIM",
            "RICOAUTO", "RIIL", "RISHABH", "RITCO", "RITES",
            "RKDL", "RKEC", "RKFORGE", "RKSWAMY", "RML",
            "ROHLTD", "ROLEXRINGS", "ROLLT", "ROLTAL", "ROSSARI",
            "ROSSELLIND", "ROTO", "ROUTE", "RPGLIFE", "RPOWER",
            "RPPINFRA", "RSWM", "RSYSTEMS", "RTNINDIA", "RTNPOWER",
            "RUBFILA", "RUBYMILLS", "RUCHI", "RUCHINFRA", "RUCHIRA",
            "RUPA", "RUSHIL", "RUSTOMJEE", "RVHL", "RVNL",
            "SABAR", "SABEVENTS", "SABTNL", "SADBHAV", "SADBHIN",
            "SAFARI", "SAGARDEEP", "SAGCEM", "SAH", "SAHYADRI",
            "SAIL", "SAKAR", "SAKHTISUG", "SAKSOFT", "SAKUMA",
            "SALASAR", "SALONA", "SALSTEEL", "SALZERELEC", "SAMBHAAV",
            "SAMHI", "SAMPANN", "SANATHAN", "SANCO", "SANDESH",
            "SANDHAR", "SANDUMA", "SANGAMIND", "SANGHIIND", "SANGHVI",
            "SANGINITA", "SANOFI", "SANSERA", "SANTOSH", "SAPPHIRE",
            "SARDAEN", "SAREGAMA", "SARLAPOLY", "SASKEN", "SASTASUNDR",
            "SATIA", "SATIN", "SATINDLTD", "SBC", "SBCL", "SBFC",
            "SBGLP", "SBICARD", "SBILIFE", "SBIN", "SCAPDVR",
            "SCHAEFFLER", "SCHAND", "SCHNEIDER", "SCI", "SDBL",
            "SEAMECLTD", "SECL", "SECURCRED", "SECURKLOUD", "SEJALLTD",
            "SELAN", "SELMC", "SENCO", "SEPC", "SEQUENT",
            "SERVOTECH", "SESHAPAPER", "SETCO", "SETUINFRA", "SFL",
            "SGIL", "SGL", "SHAHALLOYS", "SHAIVAL", "SHAKTIPUMP",
            "SHALBY", "SHALPAINTS", "SHANKARA", "SHANTI", "SHANTIDOOR",
            "SHANTIGEAR", "SHARDA", "SHARDACROP", "SHARDAMOTR", "SHAREINDIA",
            "SHEELA", "SHEETAL", "SHEMAROO", "SHILPAMED", "SHIVALIC",
            "SHIVAMAUTO", "SHIVAMILLS", "SHIVATEX", "SHK", "SHOPERSTOP",
            "SHRADHA", "SHREDIGCEM", "SHREECEM", "SHREEPUSHK", "SHREERAMA",
            "SHRENIK", "SHREYANIND", "SHREYAS", "SHRIPISTON", "SHRIRAMFIN",
            "SHRIRAMPPS", "SHYAMMETL", "SICALLOG", "SIEMENS", "SIGACHI",
            "SIGIND", "SIKKO", "SIL", "SILGO", "SILINV",
            "SILLYMONKS", "SILVERTUC", "SIMBHALS", "SIMPLEXINF", "SINTERCOM",
            "SIRCA", "SIS", "SITINET", "SIYSIL", "SJLOGISTIC",
            "SJVN", "SKFINDIA", "SKIL", "SKIPPER", "SKMEGGPROD",
            "SKYGOLD", "SLONE", "SMARTLINK", "SMCGLOBAL", "SMLISUZU",
            "SMLT", "SMSLIFE", "SMSPHARMA", "SNOWMAN", "SOBHA",
            "SOFTTECH", "SOLARA", "SOLARINDS", "SOMANYCERA", "SOMATEX",
            "SOMICONVEY", "SONACOMS", "SONAMCLOCK", "SONATSOFTW", "SOTAC",
            "SOUTHBANK", "SOUTHWEST", "SPAL", "SPANDANA", "SPARC",
            "SPCENET", "SPECIALITY", "SPECTACLE", "SPECTRUM", "SPENCERS",
            "SPIC", "SPLIL", "SPLPETRO", "SPMLINFRA", "SPORTKING",
            "SREEL", "SRF", "SRHHYPOLTD", "SRIHARI", "SRIPIPES",
            "SRIVASAVI", "SRM", "SRPL", "SSDL", "SSWL",
            "STANLEY", "STAR", "STARHEALTH", "STARPAPER", "STARTECK",
            "STCINDIA", "STEELCAS", "STEELCITY", "STEELXIND", "STEL",
            "STERTOOLS", "STLTECH", "STOVEKRAFT", "STRACON", "STYLAMIND",
            "STYRENIX", "SUBEXLTD", "SUBROS", "SUDAAN", "SUDARSCHEM",
            "SUJANAUNI", "SUKHJITS", "SULA", "SUMICHEM", "SUMITOMO",
            "SUMMIT", "SUMMITSEC", "SUNCLAY", "SUNDARAM", "SUNDRMFAST",
            "SUNFLAG", "SUNPHARMA", "SUNREST", "SUNTECK", "SUNTV",
            "SUPERHOUSE", "SUPERSHAKT", "SUPRAJIT", "SUPREMEENG", "SUPREMEIND",
            "SUPRIYA", "SURAJEST", "SURANASOL", "SURANAT&P", "SURANI",
            "SURATEX", "SURAJ", "SURYAAMBA", "SURYAROSNI", "SURYODAY",
            "SUTLEJTEX", "SUVEN", "SUVENPHAR", "SUVIDHAA", "SUZLON",
            "SVLL", "SVPGLOB", "SWANENERGY", "SWARAJENG", "SWELECTES",
            "SWIGGY", "SYMPHONY", "SYNCOMF", "SYNGENE", "SYRMA",
            "TAINWALCHM", "TAJGVK", "TAKE", "TALBROAUTO", "TANAA",
            "TANFACIND", "TANLA", "TARACHAND", "TARC", "TARIL",
            "TARMAT", "TARSONS", "TASTYBIT", "TATACHEM", "TATACOMM",
            "TATACONSUM", "TATAELXSI", "TATAINVEST", "TATAMOTORS", "TATAPOWER",
            "TATASTEEL", "TATATECH", "TATVA", "TBZ", "TCI",
            "TCIEXP", "TCNSBRANDS", "TCPLPACK", "TCS", "TDPOWERSYS",
            "TEAMLEASE", "TECHIN", "TECHM", "TECHNOPACK", "TEGA",
            "TEJASNET", "TEMBO", "TERASOFT", "TEXINFRA", "TEXMOPIPES",
            "TEXRAIL", "TFCILTD", "TGBHOTELS", "THANGAMAYL", "THEINVEST",
            "THEJO", "THERMAX", "THOMASCOOK", "THOMASCOTT",
            "THYROCARE", "TI", "TIDEWATER", "TIIL", "TIINDIA",
            "TIJARIA", "TIL", "TIMESGTY", "TIMETECHNO", "TIMKEN",
            "TIPSINDLTD", "TIRUMALCHM", "TIRUPATI", "TIRUPATIFL",
            "TITAGARH", "TITAN", "TMB", "TNPETRO", "TNPL",
            "TODAYS", "TOKYOPLAST", "TORNTPHARM", "TORNTPOWER", "TOTAL",
            "TOUCHWOOD", "TPHQ", "TPLPLASTEH", "TRACXN", "TRANSCHEM",
            "TRANSTEEL", "TRANSWIND", "TREJHARA", "TREL", "TRENT",
            "TRF", "TRIDENT", "TRIGYN", "TRIL", "TRITURBINE",
            "TRIVENI", "TRU", "TTKHLTCARE", "TTKPRESTIG", "TTML",
            "TUBEINVEST", "TULSI", "TUNWAL", "TV18BRDCST", "TVSELECT",
            "TVSHLTD", "TVSMOTOR", "TVSSRICHAK", "TVTODAY", "TVVISION",
            "UBL", "UCOBANK", "UDAICEMENT", "UDS", "UFLEX", "UFO",
            "UGARSUGAR", "UGROCAP", "UJAAS", "UJJIVAN", "UJJIVANSFB",
            "ULTRACEMCO", "UMAEXPORTS", "UMANGDAIRY", "UMESLTD", "UNICHEMLAB",
            "UNIDT", "UNIENTER", "UNIHEALTH", "UNIPARTS", "UNIPLY",
            "UNITDSPR", "UNITEDPOLY", "UNITEDTEA", "UNIVASTU", "UNIVCABLES",
            "UNIVPHOTO", "UNOMINDA", "UPL", "URBAN", "URJA",
            "USHAMART", "USK", "UTIAMC", "UTKARSHBNK", "UTTAMSUGAR",
            "V2RETAIL", "VADILAL", "VADIVARHE", "VAIBHAVGBL", "VAISHALI",
            "VAKRANGEE", "VALIANTLAB", "VALIANTORG", "VARDHMAN", "VARDMNPOLY",
            "VARROC", "VASCONEQ", "VASWANI", "VBL", "VEDL",
            "VEEKAYEM", "VELJAN", "VENKEYS", "VENUSPIPES", "VENUSREM",
            "VERA", "VERANDA", "VERTOZ", "VESUVIUS", "VETO",
            "VGUARD", "VHL", "VICEROY", "VIDHIING", "VIJAYA",
            "VIJIFIN", "VIKASECO", "VIKASLIFE", "VIKASPROP", "VIMTALABS",
            "VINATIORGA", "VINDHYATEL", "VINEETLAB", "VINNY", "VINYLINDIA",
            "VIPCLOTHNG", "VIPIND", "VIPPYSP", "VIPULLTD", "VIRINCHI",
            "VISAKAIND", "VISASTEEL", "VISESHINFO", "VISHAL", "VISHNU",
            "VISHWARAJ", "VITAL", "VIVIDHA", "VLEGOV", "VLIFEPRO",
            "VLSFINANCE", "VMART", "VMM", "VODAFONEIDEA", "VOLTAMP",
            "VOLTAS", "VRLLOG", "VSSL", "VSTIND", "VSTTILLERS",
            "VTL", "WABAG", "WALCHANNAG", "WALPAR", "WANBURY",
            "WEALTH", "WEBELSOLAR", "WEIZMANIND", "WEL", "WELCORP",
            "WELENT", "WELINV", "WELSPUNLIV", "WENDT", "WESTLIFE",
            "WEWIN", "WFL", "WHEELS", "WHIRLPOOL", "WILLAMAGOR",
            "WINDLAS", "WINDMACHIN", "WINSOL", "WIPRO", "WOCKPHARMA",
            "WONDERLA", "WORTH", "WPL", "WSI", "WSTCSTPAPR",
            "XCHANGING", "XPROINDIA", "YASHO", "YATHARTH", "YATRA",
            "YESBANK", "YUKEN", "ZAGGLE", "ZEAL", "ZEALERN",
            "ZEEMEDIA", "ZENITHEXPO", "ZENSARTECH", "ZENTEC", "ZFCVINDIA",
            "ZIMLAB", "ZODIAC", "ZOTA", "ZUARI", "ZUARIIND",
            "ZYDUSLIFE", "ZYDUSWELL",
            "NAPEROL", "PANASONIC", "PURETROP", "MISHRA", "KELLTON",
            "INFOLLION", "SIGNATURE",
            # ----- Additional NSE names for broader Top-20 scan -----
            "AARTIDRUGS", "ADANIENSOL", "ANLON", "ANTONYWASTE", "ARCHEAN", "BASILIC", "CAMEXLTD", "CINDRELL", "DIAMONDPOWER", "ENRICH", "GREENCHEF", "PIIND", "KOTAKGOLD", "AGARWALFT",
            "ARYAMAN", "CROWNTOURS", "GENCON", "HEALTHYLIFE", "JETAIRWAYS", "FIDELIT",
        ]
        _bse_extra = ["NAPEROL", "PANASONIC", "PURETROP", "MISHRA", "KELLTON", "INFOLLION", "SIGNATURE"]
        # India coverage comes from the OFFICIAL exchange scrip masters
        # (nseindia.com ~2,100 symbols + bseindia.com ~4,700 ACTIVE scrips),
        # downloaded daily and cached. First run / offline: the built-in lists
        # above are used, and the background refresh swaps in the full
        # exchange-wide lists a few seconds later.
        master = load_symbol_master_cache()
        symbols.register_master(master)   # Yahoo symbols / NSE series for every fetcher
        self._add_us_to_db(db, master.get("us", []),
                           master.get("us_names", {}), master.get("us_meta", {}),
                           master.get("us_listed", []))
        self._add_india_to_db(db,
                              master.get("nse") or _in_nse,
                              master.get("bse") or ([t for t in _in_nse] + _bse_extra),
                              master.get("nse_names", {}),
                              master.get("bse_names", {}),
                              master.get("bse_meta", {}),
                              master.get("nse_meta", {}))
        # Company name overrides for better display
        _names = {
            "AAPL": "Apple Inc", "MSFT": "Microsoft", "NVDA": "NVIDIA", "AMZN": "Amazon",
            "META": "Meta Platforms", "GOOGL": "Alphabet A", "GOOG": "Alphabet C",
            "TSLA": "Tesla", "JPM": "JPMorgan Chase", "V": "Visa", "JNJ": "Johnson & Johnson",
            "WMT": "Walmart", "PG": "Procter & Gamble", "HD": "Home Depot",
            "MA": "Mastercard", "XOM": "Exxon Mobil", "LLY": "Eli Lilly",
            "AVGO": "Broadcom", "COST": "Costco", "CRM": "Salesforce", "NFLX": "Netflix",
            "ADBE": "Adobe", "AMD": "AMD", "DIS": "Disney", "NKE": "Nike",
            "KO": "Coca-Cola", "BAC": "Bank of America", "ORCL": "Oracle",
            "CSCO": "Cisco", "GME": "GameStop", "AMC": "AMC Entertainment",
            "SPY": "S&P 500 ETF", "QQQ": "Nasdaq 100 ETF", "IWM": "Russell 2000 ETF",
            "PLTR": "Palantir", "SOFI": "SoFi", "RDDT": "Reddit Inc", "COIN": "Coinbase",
            "MSTR": "MicroStrategy", "MARA": "Marathon Digital", "RIOT": "Riot Platforms",
            "SMCI": "Super Micro", "ARM": "Arm Holdings", "HOOD": "Robinhood",
            "RBLX": "Roblox", "SNAP": "Snap Inc", "UBER": "Uber", "SHOP": "Shopify",
            "SNOW": "Snowflake", "CRWD": "CrowdStrike", "ZS": "Zscaler", "NET": "Cloudflare",
            "DDOG": "Datadog", "PANW": "Palo Alto Networks", "FTNT": "Fortinet",
            "DASH": "DoorDash", "ABNB": "Airbnb", "XYZ": "Block Inc", "AFRM": "Affirm",
            "NU": "Nu Holdings", "RIVN": "Rivian", "LCID": "Lucid", "GM": "General Motors",
            "F": "Ford Motor", "BA": "Boeing", "LMT": "Lockheed Martin",
            "NOC": "Northrop Grumman", "RTX": "RTX Corp", "GE": "GE Aerospace",
            "CAT": "Caterpillar", "DE": "John Deere", "HON": "Honeywell",
            "FDX": "FedEx", "UPS": "UPS", "UNP": "Union Pacific",
            "NEE": "NextEra Energy", "DUK": "Duke Energy", "SO": "Southern Co",
            "D": "Dominion Energy", "T": "AT&T", "VZ": "Verizon", "TMUS": "T-Mobile",
            "CMCSA": "Comcast", "CHTR": "Charter Communications",
            "PFE": "Pfizer", "MRK": "Merck", "BMY": "Bristol-Myers Squibb",
            "ABBV": "AbbVie", "AMGN": "Amgen",
            "GILD": "Gilead Sciences", "VRTX": "Vertex", "REGN": "Regeneron",
            "ISRG": "Intuitive Surgical", "SYK": "Stryker", "BSX": "Boston Scientific",
            "ABT": "Abbott Labs", "TMO": "Thermo Fisher", "DHR": "Danaher",
            "SBUX": "Starbucks", "MCD": "McDonald's", "CMG": "Chipotle",
            "YUM": "Yum! Brands", "DPZ": "Domino's", "LOW": "Lowe's",
            "TGT": "Target", "TJX": "TJX Companies",
            "ROST": "Ross Stores", "DG": "Dollar General", "DLTR": "Dollar Tree",
            "BKNG": "Booking Holdings", "MAR": "Marriott", "HLT": "Hilton",
        }
        for t, name in _names.items():
            if t in db:
                db[t]["name"] = name
        self.ticker_db = db
        log.info(f"Built ticker database: {len(db)} tickers")
    def _add_us_to_db(self, db, us_list, us_names=None, us_meta=None, us_listed=None):
        """Merge the official nasdaqtrader.com listed-stock directory into the
        ticker db. Built-in tickers (kept for autocomplete, e.g. the SPY/QQQ
        ETFs the stock filters drop) stay; master-added rows carry live=True
        so the daily refresh can replace them cleanly.
        us_listed: EVERY symbol in the directory (before the stock filters).
        A built-in ticker missing from it has left the US market (acquired,
        renamed, bankrupt: SQ, SPLK, ANSS, HES...) and is dropped - the app
        used to keep offering and scanning them forever."""
        us_names = us_names or {}
        us_meta = us_meta or {}
        if us_listed:
            listed = set(us_listed)
            for t in [t for t, m in db.items()
                      if m.get("region") == "US" and not m.get("live")
                      and t not in listed and t not in _BUILTIN_US_ETFS]:
                db.pop(t, None)
        for t in us_list:
            m = us_meta.get(t) or {}
            if t not in db:
                db[t] = {"name": _pretty_company(us_names.get(t)) or t, "region": "US",
                         "exchange": m.get("exchange", "US"), "live": True}
            elif db[t].get("name") == t and us_names.get(t):
                # a built-in row is named by its ticker ('CTAS'): searching
                # 'cintas' found nothing - the exchange list has the real name
                db[t]["name"] = _pretty_company(us_names[t]) or t
                if m.get("exchange"):
                    db[t]["exchange"] = m["exchange"]
            # sector labels (sector-relative scoring) go on built-ins too
            for k in ("sector", "industry"):
                if m.get(k) and db[t].get("region") == "US":
                    db[t][k] = m[k]
    def _add_india_to_db(self, db, nse_list, bse_list, nse_names=None, bse_names=None,
                         bse_meta=None, nse_meta=None):
        """Add India entries to the ticker db.
        nse_list: NSE trading symbols (get '<SYM>.NS') - main board EQ/BE plus
                  every EMERGE (SME, SM) company, i.e. all nseindia.com listings.
        bse_list: numeric BSE scrip codes from bseindia.com (get '<CODE>.BO',
                  which Yahoo resolves reliably), or - as offline fallback -
                  name-style symbols ('<SYM>.BO', works on Yahoo for large caps).
        bse_meta: {code: {group, mcap, industry}} from the official BSE master;
                  X / XT (BSE-only) and M / MT / MS (SME) groups are INCLUDED.
        nse_meta: {symbol: {series, listing}} from the official NSE masters.
        """
        nse_names = nse_names or {}
        bse_names = bse_names or {}
        bse_meta = bse_meta or {}
        nse_meta = nse_meta or {}
        # Sector labels for sector-aware scoring: the NSE index-constituent
        # files give an industry per company (bseindia.com's list stopped
        # publishing one); either listing of a dual-listed company inherits
        # its twin's through the shared ISIN.
        ind_by_isin, nse_by_isin = {}, {}
        for meta_map in (nse_meta, bse_meta):
            for m in meta_map.values():
                if m and m.get("isin") and m.get("industry"):
                    ind_by_isin.setdefault(str(m["isin"]).upper(), m["industry"])
        for sym, m in nse_meta.items():
            if m and m.get("isin"):
                nse_by_isin[str(m["isin"]).upper()] = sym
        for t in nse_list:
            key = f"{t}.NS"
            if key not in db:
                nm = nse_names.get(t) or t.replace("_", " ").title()
                entry = {"name": nm.title() if nm.isupper() else nm,
                         "region": "IN", "exchange": "NSE"}
                m = nse_meta.get(t) or {}
                if m.get("series"):
                    entry["series"] = m["series"]
                if m.get("listing"):
                    entry["listing"] = m["listing"]
                ind = m.get("industry") or ind_by_isin.get(str(m.get("isin") or "").upper())
                if ind:
                    entry["industry"] = ind
                db[key] = entry
        for t in bse_list:
            key = f"{t}.BO"
            if key not in db:
                nm = bse_names.get(t) or db.get(f"{t}.NS", {}).get("name") or f"BSE Scrip {t}"
                entry = {"name": nm.title() if nm.isupper() else nm,
                         "region": "IN", "exchange": "BSE"}
                m = bse_meta.get(t) or {}
                if m.get("group"):
                    entry["group"] = m["group"]
                if m.get("mcap"):
                    entry["mcap"] = m["mcap"]
                isin = str(m.get("isin") or "").upper()
                ind = m.get("industry") or ind_by_isin.get(isin)
                if ind:
                    entry["industry"] = ind
                twin = nse_by_isin.get(isin)
                if twin and f"{twin}.NS" in db:
                    entry["twin"] = f"{twin}.NS"   # same company on NSE: scanned once
                db[key] = entry
    def _symbol_master_refresh_thread(self):
        """Background: download the official NSE/BSE scrip masters (24h TTL)
        and swap them into the ticker DB when they arrive."""
        try:
            updated, master = refresh_symbol_master(force=False)
            if not updated or not getattr(self, "ticker_db", None):
                return
            nse = master.get("nse", [])
            bse = master.get("bse", [])
            us = master.get("us", [])
            def apply_update():
                db = getattr(self, "ticker_db", None)
                if not db:
                    return
                # rebuild a COPY and swap it in at the end: edited in place, a
                # running scan's lookups briefly found no .NS/.BO stock at all
                db = dict(db)
                # drop stale entries per side, re-add from fresh masters.
                # (per side: if one source failed, its entries stay intact)
                if nse:
                    for k in [k for k in db if k.endswith(".NS")]:
                        db.pop(k, None)
                if bse:
                    for k in [k for k in db if k.endswith(".BO")]:
                        db.pop(k, None)
                if us:
                    # only replace master-added US rows; built-ins (SPY etc.) stay
                    for k in [k for k, m in db.items()
                              if m.get("region") == "US" and m.get("live")]:
                        db.pop(k, None)
                    self._add_us_to_db(db, us, master.get("us_names", {}),
                                       master.get("us_meta", {}), master.get("us_listed", []))
                self._add_india_to_db(db, nse, bse,
                                      master.get("nse_names", {}),
                                      master.get("bse_names", {}),
                                      master.get("bse_meta", {}),
                                      master.get("nse_meta", {}))
                self.ticker_db = db
                try:
                    with open(os.path.join(CACHE_DIR, "ticker_db.json"), "w", encoding="utf-8") as f:
                        json.dump(db, f, ensure_ascii=False)
                except Exception:
                    pass
                log.info(f"Scrip masters refreshed - US {len(us)}, NSE {len(nse)}, BSE {len(bse)} scrips")
                self.toast(f"Exchange scrip masters updated - US {len(us)} / NSE {len(nse)} / BSE {len(bse)}", Theme.GREEN)
                try:
                    self._update_universe_label()
                except Exception:
                    pass
            self.after(0, apply_update)
        except Exception as e:
            log.debug(f"symbol master refresh thread failed: {e}")
    def _update_universe_label(self):
        us_n, nse_n, bse_n = self._top20_universe_counts()
        if getattr(self, "top20_universe_var", None) is not None:
            self.top20_universe_var.set(
                f"Universe: US ({us_n}) + NSE ({nse_n}) + BSE-only ({bse_n}) = {us_n + nse_n + bse_n}")
