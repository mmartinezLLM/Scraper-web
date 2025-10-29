"""
Módulo para gestionar proxies rotativos
"""
import random
import requests
from fake_useragent import UserAgent
from typing import Optional, Dict, List
import time
import concurrent.futures
from urllib.parse import urlparse
import socket

class ProxyManager:
    def __init__(self):
        self.current_proxy = None
        self.last_proxy_change = 0
        self.proxy_rotation_interval = 60  # 1 minuto entre rotaciones
        self.user_agent = UserAgent()
        self.working_proxies = set()
        self.failed_proxies = set()
        self.verification_timeout = 5  # timeout más corto para verificación
        self.max_retries = 3  # intentos máximos por proxy
        
        # Lista de proxies predeterminados seleccionados (proxies públicos relativamente estables)
        self.proxy_list = [
            "http://74.208.177.198:80",
            "http://51.159.115.233:3128",
            "http://20.111.54.16:8123",
            "http://138.68.235.51:80",
            "http://164.92.75.10:80",
            "http://20.205.61.143:80",
            "http://157.254.193.139:80",
            "http://51.91.157.66:80",
            "http://34.23.45.223:80",
            "http://167.172.238.6:10006"
        ]

        # Lista de proxies verificados
        self.proxy_list = []
        
        # Intentar cargar proxies
        print("🔄 Inicializando sistema de proxies...")
        self.load_proxies()
        
    def verify_proxy(self, proxy: str) -> bool:
        """Verifica si un proxy funciona correctamente"""
        if not proxy or proxy in self.failed_proxies:
            return False
            
        # Verificar formato del proxy
        try:
            # Si no tiene protocolo, agregar http://
            if not proxy.startswith(('http://', 'https://')):
                proxy = f"http://{proxy}"
                
            # Verificar que tenga puerto
            parsed = urlparse(proxy)
            if ':' not in parsed.netloc:
                return False
                
            host, port = parsed.netloc.split(':')
            
            # Verificar que el puerto sea válido
            try:
                port = int(port)
                if not (0 < port < 65536):
                    return False
            except ValueError:
                return False
                
            # Intentar conexión directa al socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.verification_timeout)
            
            if sock.connect_ex((host, port)) != 0:
                sock.close()
                return False
                
            sock.close()
            
        except Exception:
            return False
            
        # Configurar el proxy para ambos protocolos
        proxy_dict = {
            "http": proxy,
            "https": proxy.replace('http://', 'https://')
        }
        
        # URLs de prueba (sitios confiables y rápidos)
        test_urls = [
            'http://www.google.com',
            'http://www.cloudflare.com',
            'http://www.httpbin.org/ip'
        ]
        
        # Probar el proxy con varias URLs
        for url in test_urls:
            try:
                response = requests.get(
                    url,
                    proxies=proxy_dict,
                    timeout=self.verification_timeout,
                    headers=self.get_headers(),
                    verify=False
                )
                
                if response.status_code == 200:
                    return True
                    
            except Exception:
                continue
                
        return False
        
    def load_proxies(self):
        """Carga y verifica proxies de múltiples fuentes"""
        # Trabajamos directamente con la lista predefinida de proxies
        print(f"� Verificando {len(self.proxy_list)} proxies predefinidos...")
            
            # Verificar proxies en paralelo con un número limitado de workers
            verified = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                future_to_proxy = {
                    executor.submit(self.verify_proxy, proxy): proxy 
                    for proxy in self.proxy_list
                }            for future in concurrent.futures.as_completed(future_to_proxy):
                proxy = future_to_proxy[future]
                try:
                    if future.result():
                        verified.append(proxy)
                        self.working_proxies.add(proxy)
                        print(f"✅ Proxy verificado: {proxy}")
                except Exception:
                    continue
        
        # Actualizar lista de proxies verificados
        self.proxy_list = verified
        
        if not self.proxy_list:
            print("⚠️ No se encontraron proxies funcionales")
        else:
            print(f"✅ Proxies funcionales encontrados: {len(self.proxy_list)}")
            
    def get_proxy(self) -> Optional[Dict[str, str]]:
        """Obtiene un proxy aleatorio con rotación temporal y verificación"""
        current_time = time.time()
        
        # Si no hay proxies disponibles, intentar recargar
        if not self.proxy_list:
            print("🔄 No hay proxies disponibles, intentando recargar...")
            self.load_proxies()
            if not self.proxy_list:
                return None
        
        # Rotar proxy si es necesario
        if (not self.current_proxy or 
            current_time - self.last_proxy_change > self.proxy_rotation_interval):
            
            # Obtener un proxy aleatorio y verificarlo
            for _ in range(self.max_retries):
                if not self.proxy_list:
                    break
                    
                proxy_url = random.choice(self.proxy_list)
                
                # Verificar que el proxy aún funcione
                if self.verify_proxy(proxy_url):
                    self.current_proxy = {
                        "http": proxy_url,
                        "https": proxy_url.replace("http://", "https://")
                    }
                    self.last_proxy_change = current_time
                    print(f"🔄 Rotando a nuevo proxy verificado: {proxy_url}")
                    return self.current_proxy
                else:
                    # Remover proxy no funcional
                    self.mark_proxy_failed({"http": proxy_url})
                    
            # Si llegamos aquí, no se encontró un proxy funcional
            print("⚠️ No se encontró un proxy funcional después de varios intentos")
            return None
            
        return self.current_proxy
        
    def get_headers(self) -> Dict[str, str]:
        """Obtiene headers aleatorios para las peticiones"""
        return {
            'User-Agent': self.user_agent.random,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'es-ES,es;q=0.8,en-US;q=0.5,en;q=0.3',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        }
        
    def mark_proxy_failed(self, proxy: Dict[str, str]):
        """Marca un proxy como fallido y lo remueve de la lista"""
        if not proxy:
            return
            
        # Obtener la URL del proxy (intentar ambos protocolos)
        proxy_url = proxy.get('http') or proxy.get('https')
        if proxy_url:
            # Normalizar a http:// para la comparación
            proxy_url = proxy_url.replace("https://", "http://")
            
            # Remover de todas las listas de trabajo
            if proxy_url in self.proxy_list:
                self.proxy_list.remove(proxy_url)
                print(f"❌ Proxy marcado como fallido: {proxy_url}")
                
            if proxy_url in self.working_proxies:
                self.working_proxies.remove(proxy_url)
                
            self.failed_proxies.add(proxy_url)
            
            # Si era el proxy actual, forzar rotación
            if self.current_proxy and (
                proxy_url == self.current_proxy.get('http') or 
                proxy_url == self.current_proxy.get('https')
            ):
                self.current_proxy = None
                
            # Si quedan pocos proxies, intentar recargar
            if len(self.proxy_list) < 3:
                print("⚠️ Quedan pocos proxies, intentando recargar...")
                self.load_proxies()
            
    def add_proxies(self, new_proxies: List[str]):
        """Agrega nuevos proxies a la lista"""
        for proxy in new_proxies:
            if proxy not in self.proxy_list:
                self.proxy_list.append(proxy)