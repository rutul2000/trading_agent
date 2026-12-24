"""
News & Sentiment Analysis
"""
import logging
import re
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Any, Set
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict
import hashlib

logger = logging.getLogger(__name__)


class SentimentLabel(Enum):
    VERY_POSITIVE = "very_positive"
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
    VERY_NEGATIVE = "very_negative"


@dataclass
class NewsArticle:
    """News article with sentiment"""
    id: str
    headline: str
    summary: Optional[str]
    source: str
    url: str
    published_at: datetime
    fetched_at: datetime
    symbols: List[str] = field(default_factory=list)
    sentiment_score: float = 0.0  # -1 to 1
    sentiment_label: SentimentLabel = SentimentLabel.NEUTRAL
    entities: Dict[str, List[str]] = field(default_factory=dict)  # {symbol: [mentions]}
    relevance_score: float = 0.0  # 0-1


@dataclass
class SentimentAggregate:
    """Aggregated sentiment for a symbol"""
    symbol: str
    date: date
    article_count: int
    avg_sentiment: float
    sentiment_distribution: Dict[str, int]  # label -> count
    weighted_sentiment: float  # weighted by relevance/recency
    key_topics: List[str]
    top_sources: List[str]
    bullish_articles: int
    bearish_articles: int


@dataclass
class EarningsEvent:
    """Earnings calendar event"""
    symbol: str
    company_name: str
    earnings_date: date
    period: str  # Q1, Q2, Q3, Q4, FY
    estimate_eps: Optional[float]
    actual_eps: Optional[float]
    surprise_pct: Optional[float]
    revenue_estimate: Optional[float]
    revenue_actual: Optional[float]
    status: str  # upcoming, released, postponed
    sentiment_before: Optional[float]
    sentiment_after: Optional[float]


class NewsSentimentAnalyzer:
    """Analyze news sentiment for stocks"""
    
    # Financial keywords for sentiment
    POSITIVE_KEYWORDS = {
        'surge', 'jump', 'rally', 'gain', 'rise', 'climb', 'soar', 'rocket',
        'beat', 'exceed', 'outperform', 'strong', 'robust', 'healthy',
        'growth', 'expansion', 'profit', 'record', 'high', 'bullish',
        'upgrade', 'buy', 'overweight', 'positive', 'optimistic',
        'dividend', 'bonus', 'split', 'buyback', 'acquisition', 'merger',
        'partnership', 'deal', 'contract', 'order', 'win', 'award',
        'approval', 'clearance', 'launch', 'innovation', 'breakthrough'
    }
    
    NEGATIVE_KEYWORDS = {
        'fall', 'drop', 'decline', 'slide', 'plunge', 'crash', 'tumble',
        'miss', 'disappoint', 'underperform', 'weak', 'poor', 'loss',
        'downgrade', 'sell', 'underweight', 'negative', 'pessimistic',
        'concern', 'risk', 'warning', 'alert', 'investigation', 'probe',
        'lawsuit', 'litigation', 'penalty', 'fine', 'scandal', 'fraud',
        'default', 'bankruptcy', 'insolvency', 'delay', 'postpone', 'cancel',
        'recall', 'defect', 'issue', 'problem', 'challenge', 'headwind'
    }
    
    # Sector-specific keywords
    SECTOR_KEYWORDS = {
        'banking': {'npa', 'provision', 'credit', 'deposit', 'loan', 'interest margin', 'basel'},
        'it': {'digital', 'cloud', 'ai', 'automation', 'deal win', 'attrition', 'margin'},
        'pharma': {'fda', 'approval', 'patent', 'generic', 'r&d', 'pipeline', 'trial'},
        'auto': {'sales', 'dispatch', 'inventory', 'ev', 'electric', 'semiconductor'},
        'fmcg': {'volume', 'pricing', 'rural', 'urban', 'inflation', 'margin'},
        'metals': {'price', 'demand', 'china', 'export', 'import', 'production'},
        'oil_gas': {'crude', 'refining', 'crack', 'throughput', 'subsidy', 'pricing'},
    }
    
    def __init__(self):
        self.articles: List[NewsArticle] = []
        self.symbol_index: Dict[str, List[str]] = defaultdict(list)  # symbol -> article_ids
        self._compile_patterns()
    
    def _compile_patterns(self):
        """Compile regex patterns for entity extraction"""
        # Common Indian stock patterns
        self.symbol_pattern = re.compile(r'\b([A-Z]{2,10})\b')
        self.price_pattern = re.compile(r'(?:Rs\.?|₹)\s?(\d+(?:,\d+)*(?:\.\d+)?)')
        self.percent_pattern = re.compile(r'(\d+(?:\.\d+)?)\s*%')
    
    def add_article(self, article: NewsArticle) -> None:
        """Add article to index"""
        self.articles.append(article)
        for symbol in article.symbols:
            self.symbol_index[symbol].append(article.id)
        
        # Keep last 90 days
        cutoff = datetime.now() - timedelta(days=90)
        self.articles = [a for a in self.articles if a.published_at >= cutoff]
        # Rebuild index
        self.symbol_index.clear()
        for a in self.articles:
            for s in a.symbols:
                self.symbol_index[s].append(a.id)
    
    def analyze_sentiment(self, text: str, symbol: str = None) -> tuple:
        """Analyze sentiment of text (-1 to 1, label)"""
        text_lower = text.lower()
        
        # Count positive/negative keywords
        pos_count = sum(1 for kw in self.POSITIVE_KEYWORDS if kw in text_lower)
        neg_count = sum(1 for kw in self.NEGATIVE_KEYWORDS if kw in text_lower)
        
        # Sector-specific adjustment
        sector_boost = 0
        if symbol:
            sector = self._get_sector(symbol)
            if sector and sector in self.SECTOR_KEYWORDS:
                sector_kws = self.SECTOR_KEYWORDS[sector]
                sector_mentions = sum(1 for kw in sector_kws if kw in text_lower)
                sector_boost = min(sector_mentions * 0.05, 0.2)
        
        # Base score
        total = pos_count + neg_count
        if total == 0:
            score = 0.0
        else:
            score = (pos_count - neg_count) / total
        
        # Apply sector boost
        score = max(-1, min(1, score + sector_boost))
        
        # Determine label
        if score >= 0.5: label = SentimentLabel.VERY_POSITIVE
        elif score >= 0.15: label = SentimentLabel.POSITIVE
        elif score > -0.15: label = SentimentLabel.NEUTRAL
        elif score > -0.5: label = SentimentLabel.NEGATIVE
        else: label = SentimentLabel.VERY_NEGATIVE
        
        return score, label
    
    def _get_sector(self, symbol: str) -> Optional[str]:
        """Get sector for symbol (simplified)"""
        sector_map = {
            'RELIANCE': 'oil_gas', 'ONGC': 'oil_gas', 'IOC': 'oil_gas', 'BPCL': 'oil_gas',
            'TCS': 'it', 'INFY': 'it', 'WIPRO': 'it', 'HCLTECH': 'it', 'TECHM': 'it',
            'HDFCBANK': 'banking', 'ICICIBANK': 'banking', 'SBIN': 'banking', 'KOTAKBANK': 'banking', 'AXISBANK': 'banking',
            'SUNPHARMA': 'pharma', 'DRREDDY': 'pharma', 'CIPLA': 'pharma', 'DIVISLAB': 'pharma',
            'MARUTI': 'auto', 'TATAMOTORS': 'auto', 'M&M': 'auto', 'BAJAJ-AUTO': 'auto', 'EICHERMOT': 'auto',
            'HINDUNILVR': 'fmcg', 'ITC': 'fmcg', 'NESTLEIND': 'fmcg', 'BRITANNIA': 'fmcg', 'DABUR': 'fmcg',
            'TATASTEEL': 'metals', 'JSWSTEEL': 'metals', 'HINDALCO': 'metals', 'VEDL': 'metals', 'COALINDIA': 'metals',
        }
        return sector_map.get(symbol.upper())
    
    def extract_symbols(self, text: str, known_symbols: Set[str] = None) -> List[str]:
        """Extract stock symbols from text"""
        if known_symbols is None:
            # Default Nifty 50 + common
            known_symbols = {
                'RELIANCE', 'TCS', 'INFY', 'HDFCBANK', 'ICICIBANK', 'HINDUNILVR',
                'ITC', 'SBIN', 'BHARTIARTL', 'KOTAKBANK', 'LT', 'AXISBANK',
                'MARUTI', 'SUNPHARMA', 'TITAN', 'BAJFINANCE', 'ULTRACEMCO',
                'NESTLEIND', 'POWERGRID', 'NTPC', 'ONGC', 'M&M', 'TATAMOTORS',
                'TECHM', 'WIPRO', 'HCLTECH', 'ASIANPAINT', 'DRREDDY', 'CIPLA',
                'COALINDIA', 'BPCL', 'GRASIM', 'ADANIPORTS', 'BAJAJFINSV',
                'DIVISLAB', 'JSWSTEEL', 'HINDALCO', 'SBILIFE', 'HDFCLIFE',
                'BRITANNIA', 'EICHERMOT', 'HEROMOTOCO', 'UPL', 'TATACONSUM',
                'INDUSINDBK', 'BAJAJ-AUTO', 'APOLLOHOSP', 'NIFTY', 'BANKNIFTY',
                'SENSEX', 'FINNIFTY', 'MIDCPNIFTY'
            }
        
        found = set()
        words = self.symbol_pattern.findall(text.upper())
        for word in words:
            if word in known_symbols:
                found.add(word)
        
        # Also check for common company names
        name_to_symbol = {
            'RELIANCE INDUSTRIES': 'RELIANCE',
            'TATA CONSULTANCY': 'TCS',
            'INFOSYS': 'INFY',
            'HDFC BANK': 'HDFCBANK',
            'ICICI BANK': 'ICICIBANK',
            'HINDUSTAN UNILEVER': 'HINDUNILVR',
            'STATE BANK': 'SBIN',
            'BHARTI AIRTEL': 'BHARTIARTL',
            'KOTAK MAHINDRA': 'KOTAKBANK',
            'LARSEN TOUBRO': 'LT',
            'AXIS BANK': 'AXISBANK',
            'MARUTI SUZUKI': 'MARUTI',
            'SUN PHARMA': 'SUNPHARMA',
            'TITAN COMPANY': 'TITAN',
            'BAJAJ FINANCE': 'BAJFINANCE',
        }
        
        for name, symbol in name_to_symbol.items():
            if name in text.upper():
                found.add(symbol)
        
        return list(found)
    
    def compute_relevance(self, article: NewsArticle, symbol: str) -> float:
        """Compute relevance score for symbol (0-1)"""
        text = f"{article.headline} {article.summary or ''}".lower()
        symbol_lower = symbol.lower()
        
        # Direct mention in headline
        if symbol_lower in article.headline.lower():
            return 1.0
        
        # Mention in summary
        if symbol_lower in (article.summary or '').lower():
            return 0.7
        
        # Sector relevance
        sector = self._get_sector(symbol)
        if sector and sector in self.SECTOR_KEYWORDS:
            sector_kws = self.SECTOR_KEYWORDS[sector]
            mentions = sum(1 for kw in sector_kws if kw in text)
            if mentions > 0:
                return min(0.5 + mentions * 0.1, 0.8)
        
        # General market news
        market_keywords = {'market', 'nifty', 'sensex', 'stock', 'share', 'equity', 'trading'}
        if any(kw in text for kw in market_keywords):
            return 0.3
        
        return 0.1
    
    def get_symbol_sentiment(
        self, 
        symbol: str, 
        days: int = 7,
        min_relevance: float = 0.3
    ) -> SentimentAggregate:
        """Get aggregated sentiment for a symbol"""
        cutoff = datetime.now() - timedelta(days=days)
        
        # Get articles for symbol
        article_ids = self.symbol_index.get(symbol, [])
        articles = [a for a in self.articles if a.id in article_ids and a.published_at >= cutoff]
        
        if not articles:
            return SentimentAggregate(
                symbol=symbol, date=date.today(), article_count=0,
                avg_sentiment=0, sentiment_distribution={},
                weighted_sentiment=0, key_topics=[], top_sources=[],
                bullish_articles=0, bearish_articles=0
            )
        
        # Filter by relevance
        relevant_articles = []
        for a in articles:
            rel = self.compute_relevance(a, symbol)
            if rel >= min_relevance:
                relevant_articles.append((a, rel))
        
        if not relevant_articles:
            return SentimentAggregate(
                symbol=symbol, date=date.today(), article_count=0,
                avg_sentiment=0, sentiment_distribution={},
                weighted_sentiment=0, key_topics=[], top_sources=[],
                bullish_articles=0, bearish_articles=0
            )
        
        # Compute aggregates
        total_weight = sum(rel for _, rel in relevant_articles)
        weighted_sum = sum(a.sentiment_score * rel for a, rel in relevant_articles)
        weighted_sentiment = weighted_sum / total_weight if total_weight > 0 else 0
        
        simple_avg = sum(a.sentiment_score for a, _ in relevant_articles) / len(relevant_articles)
        
        # Distribution
        dist = defaultdict(int)
        bullish = 0
        bearish = 0
        for a, _ in relevant_articles:
            dist[a.sentiment_label.value] += 1
            if a.sentiment_score > 0.15:
                bullish += 1
            elif a.sentiment_score < -0.15:
                bearish += 1
        
        # Top sources
        source_counts = defaultdict(int)
        for a, _ in relevant_articles:
            source_counts[a.source] += 1
        top_sources = sorted(source_counts.keys(), key=lambda x: source_counts[x], reverse=True)[:5]
        
        # Key topics (simple keyword extraction)
        all_text = " ".join([a.headline + " " + (a.summary or "") for a, _ in relevant_articles])
        key_topics = self._extract_topics(all_text)
        
        return SentimentAggregate(
            symbol=symbol,
            date=date.today(),
            article_count=len(relevant_articles),
            avg_sentiment=round(simple_avg, 3),
            sentiment_distribution=dict(dist),
            weighted_sentiment=round(weighted_sentiment, 3),
            key_topics=key_topics,
            top_sources=top_sources,
            bullish_articles=bullish,
            bearish_articles=bearish
        )
    
    def _extract_topics(self, text: str) -> List[str]:
        """Extract key topics from text"""
        # Simple keyword-based topic extraction
        topics = []
        topic_keywords = {
            'earnings': ['earnings', 'quarter', 'result', 'profit', 'revenue'],
            'dividend': ['dividend', 'payout', 'interim', 'final'],
            'corporate_action': ['split', 'bonus', 'buyback', 'rights issue'],
            'merger_acquisition': ['merger', 'acquisition', 'takeover', 'stake'],
            'regulation': ['sebi', 'rbi', 'regulation', 'approval', 'compliance'],
            'management': ['ceo', 'cfo', 'chairman', 'director', 'appointment', 'resignation'],
            'capacity_expansion': ['expansion', 'capex', 'capacity', 'plant', 'facility'],
            'partnership': ['partnership', 'collaboration', 'joint venture', 'mou'],
            'order_win': ['order', 'contract', 'deal', 'project', 'won'],
            'macroeconomic': ['gdp', 'inflation', 'interest rate', 'repo', 'monetary policy'],
        }
        
        text_lower = text.lower()
        for topic, keywords in topic_keywords.items():
            if any(kw in text_lower for kw in keywords):
                topics.append(topic)
        
        return topics[:5]  # Top 5
    
    def get_market_sentiment(self, days: int = 1) -> Dict[str, Any]:
        """Get overall market sentiment"""
        cutoff = datetime.now() - timedelta(days=days)
        recent = [a for a in self.articles if a.published_at >= cutoff]
        
        if not recent:
            return {'sentiment': 0, 'label': 'neutral', 'article_count': 0}
        
        # Weight by recency
        now = datetime.now()
        total_weight = 0
        weighted_sum = 0
        
        for a in recent:
            hours_old = (now - a.published_at).total_seconds() / 3600
            weight = 1 / (1 + hours_old / 24)  # Decay over days
            weighted_sum += a.sentiment_score * weight
            total_weight += weight
        
        avg_sentiment = weighted_sum / total_weight if total_weight > 0 else 0
        
        if avg_sentiment >= 0.3: label = 'very_positive'
        elif avg_sentiment >= 0.1: label = 'positive'
        elif avg_sentiment > -0.1: label = 'neutral'
        elif avg_sentiment > -0.3: label = 'negative'
        else: label = 'very_negative'
        
        # Top symbols mentioned
        symbol_mentions = defaultdict(int)
        for a in recent:
            for s in a.symbols:
                symbol_mentions[s] += 1
        
        top_symbols = sorted(symbol_mentions.items(), key=lambda x: x[1], reverse=True)[:10]
        
        return {
            'sentiment': round(avg_sentiment, 3),
            'label': label,
            'article_count': len(recent),
            'top_symbols': top_symbols,
            'period_days': days
        }
    
    def detect_anomalies(self, symbol: str, days: int = 30) -> List[Dict]:
        """Detect sentiment anomalies (sudden spikes)"""
        cutoff = datetime.now() - timedelta(days=days)
        article_ids = self.symbol_index.get(symbol, [])
        articles = [a for a in self.articles if a.id in article_ids and a.published_at >= cutoff]
        
        if len(articles) < 10:
            return []
        
        # Group by day
        daily = defaultdict(list)
        for a in articles:
            day = a.published_at.date()
            daily[day].append(a.sentiment_score)
        
        daily_avg = {d: sum(s)/len(s) for d, s in daily.items()}
        dates = sorted(daily_avg.keys())
        
        if len(dates) < 5:
            return []
        
        values = [daily_avg[d] for d in dates]
        mean_val = statistics.mean(values)
        std_val = statistics.stdev(values) if len(values) > 1 else 0
        
        anomalies = []
        for i, (d, val) in enumerate(daily_avg.items()):
            if std_val > 0 and abs(val - mean_val) > 2 * std_val:
                direction = 'positive_spike' if val > mean_val else 'negative_spike'
                anomalies.append({
                    'date': d.isoformat(),
                    'sentiment': val,
                    'deviation': round((val - mean_val) / std_val, 2),
                    'direction': direction,
                    'article_count': len(daily[d])
                })
        
        return anomalies


# Convenience functions
def analyze_news_sentiment(articles: List[Dict], symbols: List[str] = None) -> Dict:
    """Analyze sentiment for a list of articles"""
    analyzer = NewsSentimentAnalyzer()
    
    known_symbols = set(symbols) if symbols else None
    
    for art in articles:
        # Extract symbols
        text = f"{art.get('headline', '')} {art.get('summary', '')}"
        found_symbols = analyzer.extract_symbols(text, known_symbols)
        
        # Analyze sentiment
        score, label = analyzer.analyze_sentiment(text)
        
        article = NewsArticle(
            id=art.get('id', hashlib.md5(text.encode()).hexdigest()[:12]),
            headline=art.get('headline', ''),
            summary=art.get('summary'),
            source=art.get('source', 'unknown'),
            url=art.get('url', ''),
            published_at=art.get('published_at', datetime.now()),
            fetched_at=datetime.now(),
            symbols=found_symbols,
            sentiment_score=score,
            sentiment_label=label
        )
        
        analyzer.add_article(article)
    
    # Get sentiment for each symbol
    results = {}
    for symbol in (symbols or list(analyzer.symbol_index.keys())[:20]):
        results[symbol] = analyzer.get_symbol_sentiment(symbol)
    
    market = analyzer.get_market_sentiment()
    
    return {
        'symbols': {s: {
            'avg_sentiment': r.avg_sentiment,
            'weighted_sentiment': r.weighted_sentiment,
            'article_count': r.article_count,
            'distribution': r.sentiment_distribution,
            'bullish': r.bullish_articles,
            'bearish': r.bearish_articles,
            'topics': r.key_topics,
            'sources': r.top_sources
        } for s, r in results.items()},
        'market': market
    }


import statistics