import json
import feedparser
import pandas as pd
from loguru import logger
from config import Config
from llm_wrapper import query_llm

class BaseAgent:
    def __init__(self):
        self.api_key = Config.AI_API_KEY
        if not self.api_key:
            logger.warning(f"AI_API_KEY missing. {self.__class__.__name__} will bypass AI.")

    def parse_json_response(self, response_str: str, default_fallback: dict):
        try:
            if not response_str:
                return default_fallback
            if response_str.startswith('```json'):
                response_str = response_str[7:-3]
            elif response_str.startswith('```'):
                response_str = response_str[3:-3]
            return json.loads(response_str)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse JSON response: {response_str} - {e}")
            return default_fallback

class TechnicalAnalystAgent(BaseAgent):
    def analyze_technicals(self, symbol: str, quant_signal: str, df: pd.DataFrame) -> dict:
        if not self.api_key or quant_signal == 'HOLD':
            return {"confidence_score": 100 if quant_signal != 'HOLD' else 0, "confirm": True if quant_signal != 'HOLD' else False}
            
        target_columns = ['close', 'volume', 'RSI_14', 'MACD_12_26_9', 'EMA_50', 'EMA_200', 'ADX_14', 'VWAP_D', 'CMF_20']
        available_columns = [col for col in target_columns if col in df.columns]
        recent_data = df.tail(5)[available_columns].to_dict('records')

        sys_prompt = "You are a specialized AI in quantitative technical analysis tracking Smart Money. ALWAYS return strictly valid JSON without markdown formatting."
        user_prompt = f"""
        You are a senior technical analyst and institutional flow expert. 
        The algorithmic system generated a '{quant_signal}' signal for {symbol}.
        Here are the last 5 periods of technical and institutional indicators:
        (Close Price, Volume, RSI, MACD, EMA 50/200, ADX, VWAP, CMF_20)
        {json.dumps(recent_data, indent=2)}

        Pay special attention to Institutional Indicators:
        - VWAP (Volume Weighted Average Price): Price relative to VWAP indicates institutional bias.
        - CMF (Chaikin Money Flow): >0 indicates Smart Money accumulation, <0 indicates distribution.

        Based on these indicators, assess the validity of the '{quant_signal}' signal.
        Respond STRICTLY in JSON format with two keys:
        - "confidence_score": an integer from 0 (completely disagree) to 100 (fully agree with signal).
        - "confirm": boolean (true if you validate the trade, false otherwise).
        """
        response = query_llm(sys_prompt, user_prompt).strip()
        return self.parse_json_response(response, {"confidence_score": 50, "confirm": True})

class FundamentalAgent(BaseAgent):
    def __init__(self):
        super().__init__()
        self.rss_url = "https://cointelegraph.com/rss"

    def fetch_recent_news(self, limit=5):
        try:
            feed = feedparser.parse(self.rss_url)
            return [entry.title for entry in feed.entries[:limit]]
        except Exception as e:
            logger.error(f"Failed to fetch RSS news: {e}")
            return []

    def analyze_news(self, symbol: str, quant_signal: str) -> dict:
        if not self.api_key or quant_signal == 'HOLD':
             return {"news_sentiment_score": 50, "confirm": True}

        headlines = self.fetch_recent_news()
        if not headlines:
            return {"news_sentiment_score": 50, "confirm": True}

        sys_prompt = "You are a specialized AI in crypto fundamentals and news sentiment analysis. ALWAYS return strictly valid JSON without markdown formatting."
        user_prompt = f"""
        You are a senior crypto fundamental analyst. We are considering a '{quant_signal}' trade for {symbol}.
        Latest headlines:
        {json.dumps(headlines, indent=2)}

        Is there any catastrophic news (hacks, major regulation, extreme FUD) that invalidates a BUY, or extreme bullish adoption invalidating a SELL?
        Respond STRICTLY in JSON format with two keys:
        - "news_sentiment_score": an integer from 0 (very bearish) to 100 (very bullish).
        - "confirm": boolean (false ONLY if the news violently contradicts the '{quant_signal}' signal, otherwise true).
        """
        response = query_llm(sys_prompt, user_prompt).strip()
        return self.parse_json_response(response, {"news_sentiment_score": 50, "confirm": True})

class RiskManagerAgent(BaseAgent):
    def evaluate_risk(self, atr: float, tech_score: int, news_score: int) -> dict:
        if not self.api_key:
             return {"sl_multiplier": Config.STOP_LOSS_ATR_MULTIPLIER, "tp_multiplier": Config.TAKE_PROFIT_ATR_MULTIPLIER}

        sys_prompt = "You are a highly conservative AI Risk Manager. ALWAYS return strictly valid JSON without markdown formatting."
        user_prompt = f"""
        Given the current market conditions:
        - ATR (Volatility): {atr}
        - Technical Analyst Confidence Score: {tech_score}/100
        - Fundamental News Sentiment Score: {news_score}/100
        
        Calculate the optimal Stop-Loss and Take-Profit ATR multipliers.
        Standard default SL is {Config.STOP_LOSS_ATR_MULTIPLIER} and TP is {Config.TAKE_PROFIT_ATR_MULTIPLIER}.
        Adjust these to be wider or tighter based on confidence and volatility.
        
        Respond STRICTLY in JSON format with two keys:
        - "sl_multiplier": float (e.g., 1.5)
        - "tp_multiplier": float (e.g., 3.0)
        """
        response = query_llm(sys_prompt, user_prompt).strip()
        default_risk = {"sl_multiplier": Config.STOP_LOSS_ATR_MULTIPLIER, "tp_multiplier": Config.TAKE_PROFIT_ATR_MULTIPLIER}
        return self.parse_json_response(response, default_risk)

class MasterOrchestratorAgent:
    def __init__(self):
        self.tech_agent = TechnicalAnalystAgent()
        self.fund_agent = FundamentalAgent()
        self.risk_agent = RiskManagerAgent()

    def get_final_decision(self, symbol: str, quant_signal: str, df: pd.DataFrame, atr: float) -> dict:
        if quant_signal == 'HOLD':
            return {"execute": False}

        logger.info(f"Orchestrator initiating Multi-Agent analysis for {quant_signal} on {symbol}...")

        # 1. Technical Analysis
        tech_analysis = self.tech_agent.analyze_technicals(symbol, quant_signal, df)
        logger.info(f"Technical Agent: {tech_analysis}")
        
        if not tech_analysis.get('confirm', False):
            logger.info("❌ Technical Agent Rejected the trade.")
            return {"execute": False}

        # 2. Fundamental Analysis
        fund_analysis = self.fund_agent.analyze_news(symbol, quant_signal)
        logger.info(f"Fundamental Agent: {fund_analysis}")
        
        if not fund_analysis.get('confirm', False):
            logger.info("❌ Fundamental Agent Rejected the trade.")
            return {"execute": False}

        # 3. Risk Management
        risk_params = self.risk_agent.evaluate_risk(
            atr, 
            tech_analysis.get('confidence_score', 50), 
            fund_analysis.get('news_sentiment_score', 50)
        )
        logger.info(f"Risk Manager Agent: Assigned Risk Parameters - {risk_params}")

        logger.info("✅ Multi-Agent Swarm CONFIRMED the trade.")
        return {
            "execute": True,
            "sl_multiplier": risk_params.get('sl_multiplier', Config.STOP_LOSS_ATR_MULTIPLIER),
            "tp_multiplier": risk_params.get('tp_multiplier', Config.TAKE_PROFIT_ATR_MULTIPLIER)
        }
