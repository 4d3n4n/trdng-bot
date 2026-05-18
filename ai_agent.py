from loguru import logger
import pandas as pd
from config import Config
import json
import feedparser
from llm_wrapper import query_llm

class AIAgent:
    def __init__(self):
        self.api_key = Config.AI_API_KEY
        self.rss_url = "https://cointelegraph.com/rss"
        if not self.api_key:
            logger.warning("AI_API_KEY is not set. AI Agent will be bypassed.")

    def fetch_recent_news(self, limit=5):
        """Fetch the latest headlines from crypto RSS feeds."""
        try:
            feed = feedparser.parse(self.rss_url)
            headlines = [entry.title for entry in feed.entries[:limit]]
            return headlines
        except Exception as e:
            logger.error(f"Failed to fetch RSS news: {e}")
            return []

    def validate_technical_sentiment(self, symbol: str, quant_signal: str, df: pd.DataFrame) -> bool:
        """
        Query the LLM to get a sentiment score and confirm/reject the quantitative signal.
        Returns True if the AI confirms the signal, False otherwise.
        """
        if not self.api_key:
            # If no API key, bypass AI and trust the quant signal
            return True

        if quant_signal == 'HOLD':
            return False

        try:
            # Prepare summary of recent market data
            recent_data = df.tail(5)[['close', 'volume', 'RSI_14', 'MACD_12_26_9']].to_dict('records')

            system_prompt = "You are a specialized AI in financial market analysis. ALWAYS return JSON."

            user_prompt = f"""
            You are a senior quantitative analyst and crypto trading expert.
            The algorithmic system has generated a '{quant_signal}' signal for {symbol}.
            Here are the last 5 periods of data (Close Price, Volume, RSI, MACD):
            {json.dumps(recent_data, indent=2)}

            Based on this technical data, do you confirm the '{quant_signal}' signal?
            Respond strictly in JSON format with two keys:
            - "sentiment_score": an integer from 0 (very bearish) to 100 (very bullish).
            - "confirm": a boolean (true if you validate the trade, false otherwise).
            """

            result_str = query_llm(system_prompt, user_prompt).strip()

            if not result_str:
                return False

            # Ensure we parse the JSON correctly
            # (In production, use function calling or more robust parsing)
            try:
                # Strip potential markdown formatting
                if result_str.startswith('```json'):
                    result_str = result_str[7:-3]

                result = json.loads(result_str)
                confirm = result.get('confirm', False)
                score = result.get('sentiment_score', 50)

                logger.info(f"AI Sentiment Score: {score}/100. AI Confirmation: {confirm}")
                return confirm

            except json.JSONDecodeError:
                logger.error(f"Failed to parse AI technical response: {result_str}")
                return False

        except Exception as e:
            logger.error(f"Error during AI technical validation: {e}")
            return False

    def validate_news_sentiment(self, symbol: str, quant_signal: str) -> bool:
        """
        Query the LLM to get a news sentiment score based on recent headlines.
        Returns True if news is supportive or neutral, False if news is heavily against the trade.
        """
        if not self.api_key:
            return True

        headlines = self.fetch_recent_news()
        if not headlines:
            # If no news fetched, don't block the trade
            return True

        try:
            system_prompt = "You are a specialized AI in crypto news fundamental analysis. ALWAYS return JSON."

            user_prompt = f"""
            You are a senior crypto fundamental analyst.
            The algorithmic system has generated a '{quant_signal}' signal for {symbol}.
            Here are the latest cryptocurrency news headlines:
            {json.dumps(headlines, indent=2)}

            Based strictly on these headlines, is there any catastrophic news that should cancel this '{quant_signal}' trade?
            If the signal is BUY, catastrophic news includes hacks, regulations, or massive dumps.
            If the signal is SELL, catastrophic news includes massive unexpected bullish adoption.

            Respond strictly in JSON format with two keys:
            - "news_score": an integer from 0 (very bearish) to 100 (very bullish).
            - "confirm": a boolean (false ONLY if the news violently contradicts the '{quant_signal}' signal, otherwise true).
            """

            result_str = query_llm(system_prompt, user_prompt).strip()

            if not result_str:
                return False

            try:
                if result_str.startswith('```json'):
                    result_str = result_str[7:-3]

                result = json.loads(result_str)
                confirm = result.get('confirm', True)
                score = result.get('news_score', 50)

                logger.info(f"AI News Sentiment Score: {score}/100. News Confirmation: {confirm}")
                return confirm

            except json.JSONDecodeError:
                logger.error(f"Failed to parse AI news response: {result_str}")
                return False

        except Exception as e:
            logger.error(f"Error during AI news validation: {e}")
            return False

    def get_dual_agent_decision(self, symbol: str, quant_signal: str, df: pd.DataFrame) -> bool:
        """
        Master method requiring BOTH Technical and News AI agents to validate the trade.
        """
        if quant_signal == 'HOLD':
            return False

        logger.info(f"Consulting Dual AI Agents for {quant_signal} on {symbol}...")

        tech_valid = self.validate_technical_sentiment(symbol, quant_signal, df)
        if not tech_valid:
            logger.info("❌ Technical Agent Rejected the trade.")
            return False

        news_valid = self.validate_news_sentiment(symbol, quant_signal)
        if not news_valid:
            logger.info("❌ News Agent Rejected the trade due to conflicting fundamentals.")
            return False

        logger.info("✅ Dual AI Agents CONFIRMED the trade.")
        return True
