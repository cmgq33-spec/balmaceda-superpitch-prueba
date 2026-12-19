"""Cerebro de PRUEBA gratuito: no llama a Claude. Sirve para probar recepción, firma, memoria y borradores."""
from .brain import Decision


class StubBrain:
    async def decide(self, history, today):
        return Decision(action="reply", etapa="prueba",
                        text="Mensaje de prueba recibido. Este asistente está en modo de prueba técnica.")
