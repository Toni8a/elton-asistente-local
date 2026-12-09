"""Sesión de Elton: el estado de UNA conversación (cierra el hallazgo H).

Cada entrada (la terminal, en el futuro la app web o el teléfono) crea su
propia Sesion. Nada de lo que hay aquí se comparte entre sesiones: historial,
modos, recuerdo pendiente de confirmar, métricas de la última respuesta y el
motor elegido para la conversación. Lo compartido (memoria persistente,
configuración y salud de los motores) vive en sus módulos, con su bloqueo.

Una sesión es de un solo usuario a la vez: no se usa desde dos hilos a la vez.
"""

import secrets


class Sesion:
    def __init__(self):
        # Aleatorio e impredecible: Elton Control solo deja confirmar una
        # solicitud a la sesión que la creó, y el registro anota este id.
        self.id = secrets.token_hex(16)
        self.historial = []
        # Modo cuya instrucción ya está en el historial; solo se reenvía al cambiar.
        self.modo_en_historial = None
        # None: rápido por defecto y profundo automático en tareas complejas.
        self.modo_preferido = None
        # Id de la solicitud de Elton Control que espera la confirmación del dueño.
        self.recuerdo_pendiente = None
        # Id de la solicitud del asistente (recordatorio, nota, lista) que espera
        # la confirmación del dueño. Como mucho hay una de las dos pendiente.
        self.asistente_pendiente = None
        # Recordatorios vencidos ya avisados en esta conversación (no repetir).
        self.vencidos_avisados = set()
        self.metricas_ultima_respuesta = {}
        self.metricas_ultima_memoria = {}
        # Motor «pegado» a esta conversación (lo gestiona motores.py).
        self.motor = None
        # Perfil del dueño (docs/MEMORIA_AUTOMATICA.md). Bloque de datos que va
        # tras el system en cada petición; None = cargarlo en el próximo turno.
        self.perfil_contexto = None
        self.perfil_ids = set()            # recuerdos ya incluidos en ese bloque
        # Aprendizaje automático: solo frases del dueño que pasaron el filtro
        # previo, a la espera de su turno (nunca texto de Elton).
        self.turnos = 0
        self.perfil_candidatos = []
        self.perfil_ultima_propuesta = None   # turno de la última propuesta
        self.perfil_propuestas = 0
        self.perfil_extracciones = 0
        self.perfil_descartados = set()       # claves ya propuestas: no repetir
        self.metricas_ultimo_aprendizaje = {}

    def __repr__(self):
        # Nunca el contenido de la conversación: solo el id.
        return f"Sesion({self.id[:8]}…)"
