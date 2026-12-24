from typing import Dict, Optional, Any, List
from .base import BrokerBase, BrokerType, BrokerRegistry
from .zerodha import ZerodhaBroker
from ..config import settings
import logging

logger = logging.getLogger(__name__)

# Register broker implementations
BrokerRegistry.register(BrokerType.ZERODHA, ZerodhaBroker)

# Placeholder imports for other brokers (to be implemented)
# from .upstox import UpstoxBroker
# from .angelone import AngelOneBroker
# from .fyers import FyersBroker
# BrokerRegistry.register(BrokerType.UPSTOX, UpstoxBroker)
# BrokerRegistry.register(BrokerType.ANGELONE, AngelOneBroker)
# BrokerRegistry.register(BrokerType.FYERS, FyersBroker)


class BrokerFactory:
    """Factory for creating and managing broker connections"""
    
    def __init__(self):
        self._active_brokers: Dict[BrokerType, BrokerBase] = {}
        self._broker_configs: Dict[BrokerType, Dict[str, Any]] = {}
    
    def get_config_for_broker(self, broker_type: BrokerType) -> Dict[str, Any]:
        """Get configuration for a broker type from settings"""
        configs = {
            BrokerType.ZERODHA: {
                "api_key": settings.zerodha_api_key,
                "api_secret": settings.zerodha_api_secret,
                "access_token": settings.zerodha_access_token,
                "user_id": settings.zerodha_user_id,
            },
            BrokerType.UPSTOX: {
                "api_key": settings.upstox_api_key,
                "api_secret": settings.upstox_api_secret,
                "access_token": settings.upstox_access_token,
            },
            BrokerType.ANGELONE: {
                "api_key": settings.angelone_api_key,
                "client_id": settings.angelone_client_id,
                "pin": settings.angelone_pin,
                "totp_secret": settings.angelone_totp_secret,
            },
            BrokerType.FYERS: {
                "app_id": settings.fyers_app_id,
                "secret_key": settings.fyers_secret_key,
                "access_token": settings.fyers_access_token,
            },
        }
        return configs.get(broker_type, {})
    
    def create_broker(self, broker_type: BrokerType, config: Optional[Dict] = None) -> BrokerBase:
        """Create a broker instance"""
        if config is None:
            config = self.get_config_for_broker(broker_type)
        
        # Filter out None values
        config = {k: v for k, v in config.items() if v is not None}
        
        broker = BrokerRegistry.create(broker_type, config)
        self._active_brokers[broker_type] = broker
        self._broker_configs[broker_type] = config
        
        logger.info(f"Created broker: {broker_type.value}")
        return broker
    
    def get_broker(self, broker_type: BrokerType) -> Optional[BrokerBase]:
        """Get active broker instance"""
        return self._active_brokers.get(broker_type)
    
    def get_all_brokers(self) -> Dict[BrokerType, BrokerBase]:
        """Get all active brokers"""
        return self._active_brokers.copy()
    
    def remove_broker(self, broker_type: BrokerType) -> None:
        """Remove broker instance"""
        if broker_type in self._active_brokers:
            del self._active_brokers[broker_type]
        if broker_type in self._broker_configs:
            del self._broker_configs[broker_type]
        BrokerRegistry.remove(broker_type)
    
    async def connect_all(self) -> Dict[BrokerType, bool]:
        """Connect all configured brokers"""
        results = {}
        for broker_type, config in self._broker_configs.items():
            broker = self._active_brokers.get(broker_type)
            if broker:
                try:
                    results[broker_type] = await broker.connect()
                except Exception as e:
                    logger.error(f"Failed to connect {broker_type}: {e}")
                    results[broker_type] = False
        return results
    
    async def disconnect_all(self) -> None:
        """Disconnect all brokers"""
        for broker in self._active_brokers.values():
            try:
                await broker.disconnect()
            except Exception as e:
                logger.error(f"Error disconnecting broker: {e}")
        self._active_brokers.clear()
    
    def get_available_brokers(self) -> List[BrokerType]:
        """Get list of available (registered) broker types"""
        return BrokerRegistry.list_registered()
    
    def is_broker_configured(self, broker_type: BrokerType) -> bool:
        """Check if broker has required configuration"""
        config = self.get_config_for_broker(broker_type)
        if broker_type == BrokerType.ZERODHA:
            return bool(config.get("api_key") and config.get("api_secret"))
        elif broker_type == BrokerType.UPSTOX:
            return bool(config.get("api_key") and config.get("api_secret"))
        elif broker_type == BrokerType.ANGELONE:
            return bool(config.get("api_key") and config.get("client_id"))
        elif broker_type == BrokerType.FYERS:
            return bool(config.get("app_id") and config.get("secret_key"))
        return False


# Global factory instance
broker_factory = BrokerFactory()