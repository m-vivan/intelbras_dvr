"""O vídeo convertido sai em 16:9 mesmo quando o DVR grava em 1080N."""
from custom_components.intelbras_dvr.playback import _filters


def test_proporcao_e_marcada_em_toda_velocidade():
    for speed in (1, 2, 4, 8):
        assert _filters(960, speed).endswith(",setsar=1")
