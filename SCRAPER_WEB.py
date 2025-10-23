import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from collections import deque, defaultdict, Counter
import time
import pandas as pd
import re
from datetime import datetime
import threading
import os
import random
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

class SEOAnalyzer:
    def __init__(self, base_url, max_pages=10, delay=1, specific_urls=None):
        # Configuración de timeouts
        self.connect_timeout = 17
        self.read_timeout = 42
        self.total_timeout = 47
        self.link_timeout = 7
        self.base_url = base_url
        self.max_pages = max_pages  # 0 => busquedas limitadas
        self.delay = delay
        self.specific_urls = specific_urls
        self.visited = set()
        self.to_visit = deque([base_url])
        self.results = []
        self.is_running = True
        self.broken_links = []
        self.redirected_urls = []
        self.url_structure = defaultdict(list)
        
        if self.specific_urls:
            self.to_visit = deque(self.specific_urls)
            self.max_pages = len(self.specific_urls)
        
        self.session = requests.Session()
        # Lista de User-Agents para rotar y reducir bloqueos de rastreo
        self.user_agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:116.0) Gecko/20100101 Firefox/116.0',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Safari/605.1.15',
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36',
            'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148'
        ]
        
        retry_strategy = Retry(
            total=3,  # número total de reintentos
            backoff_factor=0.5,  # factor de retroceso entre intentos (0.5 = 0.5s, 1s, 2s)
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
            raise_on_status=False  # no lanzar excepciones en códigos de estado
        )
        
        # Configurar el adaptador HTTP con un pool de conexiones más grande y amplio
        adapter = HTTPAdapter(
            max_retries=retry_strategy,
            pool_connections=25,  # número de conexiones en el pool
            pool_maxsize=50,     # máximo de conexiones por host
            pool_block=False     # no bloquear cuando el pool está lleno
        )
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        
        self.session.headers.update({
            'User-Agent': random.choice(self.user_agents),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Cache-Control': 'no-cache',
            'Pragma': 'no-cache'
        })
        
        # Control adaptativo de delays
        self.min_delay = 0.3  # delay minimo entre requests
        self.max_delay = float(delay)  # delay maximo
        self.current_delay = self.min_delay  # delay actual
        self.response_times = [] 
        self.max_response_times = 40  # tamaño del historial
        
        # Configuración de procesamiento por lotes
        self.batch_size = 15  # número de enlaces a verificar en paralelo
        self.domain_delays = {}  # delays específicos por dominio
        # Registros detallados de enlaces y imágenes
        self.link_records = []
        self.image_records = []  # Almacenará detalles de imágenes (URL, ALT, etc)
    # Registros detallados de enlaces: cada item será dict con source, target, tipo, status_code, roto
        self.link_records = []
    # Registros detallados de imágenes: cada item será dict con source, img_url, has_alt, alt_text
        self.image_records = []
    
    def stop_crawling(self):
        self.is_running = False

    def get_request_headers(self):
        """Return headers for a single request with a rotated User-Agent.

        Use per-request headers instead of mutating session.headers to keep thread-safety.
        """
        headers = dict(self.session.headers)
        try:
            headers['User-Agent'] = random.choice(self.user_agents)
        except Exception:
            pass
        return headers
    
    def is_valid_url(self, url):
        parsed = urlparse(url)
        base_parsed = urlparse(self.base_url)
        
        if parsed.netloc != base_parsed.netloc:
            return False
        
        excluded_extensions = ['.pdf', '.jpg', '.jpeg', '.png', '.gif', '.doc', '.docx', '.zip', '.rar', '.mp4', '.avi', '.mp3']
        if any(url.lower().endswith(ext) for ext in excluded_extensions):
            return False
            
        if any(url.lower().startswith(prefix) for prefix in ['mailto:', 'tel:', 'javascript:']):
            return False
            
        return True
    
    def analyze_url_structure(self, url):
        # Solo devolvemos la longitud de la URL
        return {
            'longitud_url': len(url)
        }
    
    def extract_seo_data(self, url, soup, response):
        start_time = time.time()
        
        # Construyo el dict:
        data = {
            'URL': url,
            'Status Code': response.status_code,
            'H1': "",
            'Meta Titulo': '',
            'Meta Description': '',
            'Longitud Meta Titulo': 0,
            'Longitud Meta Description': 0,
            'H2': "",
            'Palabras Clave': '',
            'Canonical': '',
            'Robots': '',
            'Word Count': 0
        }
        
        # Longitud de la URL
        url_analysis = self.analyze_url_structure(url)
        data.update(url_analysis)
        
        # Meta Titulo
        title_tag = soup.find('title')
        title_text = title_tag.get_text().strip() if title_tag and title_tag.get_text() else ''
        data['Meta Titulo'] = title_text
        
        # Meta Description
        meta_desc_tag = soup.find('meta', attrs={'name': 'description'})
        desc_text = meta_desc_tag.get('content', '').strip() if meta_desc_tag else ''
        data['Meta Description'] = desc_text

        # H1
        h1_tags = soup.find_all('h1')
        h1_texts = [h1.get_text().strip() for h1 in h1_tags if h1.get_text().strip()]
        data['H1'] = ' | '.join(h1_texts)
        data['Cantidad H1'] = len(h1_texts)

        # Añadimos las longitudes después de Meta Description (orden solicitado)
        data['Longitud Meta Titulo'] = len(title_text)
        data['Longitud Meta Description'] = len(desc_text)
        
        # H2
        h2_tags = soup.find_all('h2')
        h2_texts = [h2.get_text().strip() for h2 in h2_tags if h2.get_text().strip()]
        data['H2'] = ' | '.join(h2_texts)
        
    # Texto y conteo de palabras
        text_content = soup.get_text(separator=' ')
        words = re.findall(r'\b\w+\b', text_content.lower())
        data['Word Count'] = len(words)
        
        # Generar Palabras Clave (top 10 sin stopwords) y guardarlas como cadena
        stop_words = {'el', 'la', 'de', 'que', 'y', 'en', 'un', 'es', 'se', 'no', 'te', 'lo', 'le', 'da', 'su', 'al', 'como', 'más', 'pero', 'sus', 'ya', 'o', 'este', 'sí', 'por', 'qué', 'para', 'está', 'si','con', 'los', 'las', 'del', 'una' 'cookies', 'coockies', 'será'}
        word_freq = Counter(words)
        content_words = {word: count for word, count in word_freq.items() if word not in stop_words and len(word) > 3}
        top_keywords = [k for k, v in Counter(content_words).most_common(10)]
        data['Palabras Clave'] = ', '.join(top_keywords)
        
        # Canonical
        canonical = soup.find('link', rel='canonical')
        if canonical:
            data['Canonical'] = canonical.get('href', '')
        
        # Robots
        robots = soup.find('meta', attrs={'name': 'robots'})
        if robots:
            data['Robots'] = robots.get('content', '')

        # Hreflang: recoger etiquetas <link rel=alternate hreflang=xx href">
        hreflangs = []
        try:
            for link in soup.find_all('link', rel=lambda v: v and 'alternate' in v):
                lang = link.get('hreflang')
                href = link.get('href')
                if lang and href:
                    full_href = urljoin(url, href)
                    hreflangs.append(f"{lang}:{full_href}")
        except Exception:
            pass
        data['Hreflang'] = ', '.join(hreflangs)

        return data
    
    def adjust_delay(self, response_time, domain):
        """Ajusta el delay basado en tiempo de respuesta y dominio"""
        # Actualizar historial de tiempos de respuesta
        self.response_times.append(response_time)
        if len(self.response_times) > self.max_response_times:
            self.response_times.pop(0)
        
        # Calcular delay específico para el dominio
        avg_time = sum(self.response_times) / len(self.response_times)
        if response_time > avg_time * 1.5:  
            self.domain_delays[domain] = min(self.max_delay, 
                                          self.domain_delays.get(domain, self.min_delay) * 1.2)
        else:
            self.domain_delays[domain] = max(self.min_delay,
                                          self.domain_delays.get(domain, self.min_delay) * 0.8)
    
    def get_domain_delay(self, domain):
        """Obtiene el delay actual para un dominio"""
        return self.domain_delays.get(domain, self.min_delay)
    
    def check_broken_links(self, url, links):
        """Versión optimizada que procesa enlaces en lotes"""
        from urllib.parse import urlparse
        from concurrent.futures import ThreadPoolExecutor
        import time
        
        def check_single_link(link_data):
            link, source_url = link_data
            try:
                href = link.get('href', '')
                if not href:
                    return None
                
                # Convertir a URL absoluta si es relativa o incompleta
                if not href.startswith(('http://', 'https://', 'mailto:', 'tel:')):
                    href = urljoin(source_url, href)
                
                if not href.startswith('http'):
                    return None
                
                # Obtener dominio para control del delay
                domain = urlparse(href).netloc
                
                # Aplicar delay específico del dominio
                time.sleep(self.get_domain_delay(domain))
                
                # Rotar User-Agent
                self.session.headers.update({'User-Agent': random.choice(self.user_agents)})
                
                start_time = time.time()
                link_response = None
                try:
                    # Intento HEAD primero
                    link_response = self.session.head(href, timeout=5, allow_redirects=True)
                except Exception:
                    try:
                        # Fallback a GET si HEAD falla
                        link_response = self.session.get(href, timeout=7, allow_redirects=True, 
                                                      stream=True)
                        # Leer solo un fragmento
                        next(link_response.iter_content(chunk_size=64), b'')
                    except Exception:
                        pass
                
                response_time = time.time() - start_time
                self.adjust_delay(response_time, domain)
                
                status_code = getattr(link_response, 'status_code', None)
                if status_code is None or status_code >= 400:
                    return {
                        'source_url': source_url,
                        'broken_url': href,
                        'status_code': status_code if status_code is not None else 'Error/Timeout'
                    }
                return None
                
            except Exception:
                return {
                    'source_url': source_url,
                    'broken_url': href if 'href' in locals() else 'Unknown',
                    'status_code': 'Timeout/Error'
                }
        
        # Preparar lotes de enlaces para procesar
        link_batches = []
        batch = []
        for link in links[:50]:  # Limitamos a 50 enlaces por página
            batch.append((link, url))
            if len(batch) >= self.batch_size:
                link_batches.append(batch)
                batch = []
        if batch:
            link_batches.append(batch)
        
        broken_count = 0
        # Procesar cada lote en paralelo
        with ThreadPoolExecutor(max_workers=min(self.batch_size, 5)) as executor:
            for batch in link_batches:
                results = list(executor.map(check_single_link, batch))
                # Filtrar None y agregar enlaces rotos
                broken_links = [r for r in results if r is not None]
                self.broken_links.extend(broken_links)
                broken_count += len(broken_links)
        
        return broken_count
    
    def crawl_page(self, url, progress_callback=None, progress_data=None):
        try:
            if not self.is_running:
                return
                
            if progress_callback:
                progress_callback(f"🔍 Analizando: {url}", progress_data)

            # helper de logging seguro: usa progress_callback si está, sino intenta self.log_message si existe
            def safe_log(msg):
                try:
                    if progress_callback:
                        progress_callback(msg, progress_data)
                    elif hasattr(self, 'log_message'):
                        try:
                            self.log_message(msg)
                        except Exception:
                            pass
                except Exception:
                    pass
            
                # Aumentar timeout para sitios lentos y agregar logging
            response = None
            used_playwright = False    
            try:
                    safe_log(f"🌐 Iniciando request a {url}")
                    start_time = time.time()
                    response = self.session.get(url, timeout=30, allow_redirects=True)
                    elapsed = time.time() - start_time
                    safe_log(f"⏱️ Tiempo de respuesta: {elapsed:.2f}s ({len(response.content)} bytes)")
                    # Actualizar delay adaptativo
                    domain = urlparse(url).netloc   
                    self.adjust_delay(elapsed, domain)
            except Exception as e:
                    safe_log(f"⚠️ Error en request inicial: {str(e)}")
                    raise

            # Si obtenemos 403 o una página de Cloudflare que requiere JS, intentar fallback con Playwright
            used_playwright = False
            try:
                body_text = response.text.lower() if response is not None and hasattr(response, 'text') else ''
                server_hdr = response.headers.get('server', '').lower() if response is not None and hasattr(response, 'headers') else ''
                if response.status_code == 403 or 'cloudflare' in server_hdr or 'just a moment' in body_text or 'challenge' in body_text:
                    try:
                        from playwright.sync_api import sync_playwright
                        safe_log(f"🔁 Fallback: usando Playwright para renderizar {url} (modo anti-detección)")
                        with sync_playwright() as p:
                            # Rotar User-Agent si está disponible
                            try:
                                ua = random.choice(self.user_agents) if hasattr(self, 'user_agents') and self.user_agents else None
                            except Exception:
                                ua = None

                            browser = p.chromium.launch(headless=True, args=['--no-sandbox'])

                            # Crear contexto con parámetros que ayudan a evitar detección
                            context_args = {}
                            if ua:
                                context_args['user_agent'] = ua
                            # Ajustes según zona del usuario
                            context_args['locale'] = 'es-ES'
                            context_args['timezone_id'] = 'America/Bogota'
                            context_args['viewport'] = {'width': 1280, 'height': 720}

                            context = browser.new_context(**context_args)

                            # Init script para spoofear propiedades usadas por detección automática de navegadores automatizados
                            try:
                                context.add_init_script("""
                                    Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                                    Object.defineProperty(navigator, 'languages', {get: () => ['es-ES','es']});
                                    Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
                                    window.navigator.chrome = { runtime: {} };
                                """)
                            except Exception:
                                # Si add_init_script falla, seguimos sin el script
                                pass

                            page = context.new_page()
                            # Navegar esperando DOMContentLoaded que suele ser suficiente y más confiable
                            try:
                                page.goto(url, wait_until='domcontentloaded', timeout=45000)
                                # pequeña espera adicional para que JS pueda ejecutar tareas cortas
                                page.wait_for_timeout(1000)
                            except Exception:
                                # intentar una navegación más simple si falla
                                try:
                                    page.goto(url, timeout=45000)
                                    page.wait_for_timeout(1000)
                                except Exception as e:
                                    safe_log(f"⚠️ Playwright navegación falló para {url}: {e}")

                            rendered = page.content()
                            final = page.url
                            try:
                                context.close()
                            except Exception:
                                pass
                            try:
                                browser.close()
                            except Exception:
                                pass

                        # Construir un objeto simple similar a response para mantener el código existente
                        class SimpleResp:
                            pass
                        response = SimpleResp()
                        response.status_code = 200
                        response.url = final
                        response.content = rendered.encode('utf-8')
                        used_playwright = True
                    except ImportError:
                        safe_log("⚠️ Playwright no está instalado. Instálalo con: pip install playwright && playwright install")
                    except Exception as e:
                        safe_log(f"⚠️ Error al usar Playwright para {url}: {e}")

            except Exception:
                # si algo falla en la detección, seguimos con el response original
                pass

            if response and getattr(response, 'history', None):
                self.redirected_urls.append({
                    'original': url,
                    'final': response.url,
                    'redirects': len(response.history) if not used_playwright else 0
                })

            soup = BeautifulSoup(response.content, 'html.parser')
            page_data = self.extract_seo_data(url, soup, response)
            
            # Recolectar imágenes de la página (sin duplicados)
            seen_imgs = set()
            for img in soup.find_all('img'):
                # Intentar obtener URL de la imagen de varios atributos posibles
                img_src = None
                for attr in ['src', 'data-src', 'data-srcset', 'srcset']:
                    val = img.get(attr, '').strip()
                    if val:
                        # Para srcset, tomar la primera URL (normalmente la de mayor calidad)
                        if attr in ['srcset', 'data-srcset']:
                            try:
                                val = val.split(',')[0].strip().split(' ')[0]
                            except Exception:
                                continue
                        img_src = val
                        break

                # Si aún no hay src, buscar en styles background-image
                if not img_src:
                    style = img.get('style', '')
                    if 'background-image' in style.lower():
                        try:
                            # Extraer URL de background-image: url('...')
                            import re
                            match = re.search(r'url\([\'"]?(.*?)[\'"]?\)', style)
                            if match:
                                img_src = match.group(1)
                        except Exception:
                            pass

                if not img_src:
                    continue

                # Convertir a URL absoluta si es relativa
                try:
                    img_url = urljoin(url, img_src)
                    # Validar que la URL es válida
                    if not any(img_url.startswith(proto) for proto in ['http://', 'https://', 'data:']):
                        continue
                except Exception:
                    continue
                
                # Evitar duplicados en la misma página
                if img_url in seen_imgs:
                    continue
                seen_imgs.add(img_url)
                
                # Obtener atributo ALT
                alt_text = img.get('alt', '')
                
                # Determinar tipo de imagen
                img_type = ''
                # 1. Intentar por extensión de la URL
                if '.' in img_url and not img_url.startswith('data:'):
                    img_ext = os.path.splitext(img_url.split('?')[0].lower())[1].lstrip('.')
                    if img_ext in ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'ico', 'bmp']:
                        img_type = img_ext.upper()
                
                # 2. Si no hay extensión, buscar en atributos types
                if not img_type:
                    for attr in ['type', 'data-type']:
                        type_val = img.get(attr, '').lower()
                        if type_val:
                            if 'image/' in type_val:
                                img_type = type_val.split('/')[-1].upper()
                            break

                # 3. Para URLs data:
                if not img_type and img_url.startswith('data:'):
                    try:
                        mime_type = img_url.split(';')[0].split(':')[1].lower()
                        if 'image/' in mime_type:
                            img_type = mime_type.split('/')[-1].upper()
                    except Exception:
                        pass

                # Si aún no hay tipo pero la URL es válida, intentar HEAD request
                if not img_type and not img_url.startswith('data:'):
                    try:
                        # Rotar User-Agent para evitar bloqueos 
                        try:
                            self.session.headers.update({'User-Agent': random.choice(self.user_agents)})
                        except Exception:
                            pass
                        resp = self.session.head(img_url, timeout=5, allow_redirects=True)
                        content_type = resp.headers.get('content-type', '').lower()
                        if 'image/' in content_type:
                            img_type = content_type.split('/')[-1].upper()
                    except Exception:
                        pass

                # Si todo falla, marcar como desconociudo
                if not img_type:
                    img_type = 'Desconocido'

                self.image_records.append({
                    'Página Origen': url,
                    'URL Imagen': img_url,
                    '¿Tiene ALT?': bool(alt_text),
                    'ALT': alt_text,
                    'Tipo Imagen': img_type
                })
           
            # Analizar enlaces en todos los modos
            links = soup.find_all('a', href=True)
            # Revisar primeros enlaces para broken links list (la función check_broken_links también actualiza self.broken_links). No almacenamos el conteo en page_data
            _ = self.check_broken_links(url, links)

            # Clasificamos y registramos enlaces en link_records
            seen_links = set()
            for link in links:
                    href = link.get('href', '').strip()
                    if not href:
                        continue
                    full_url = urljoin(url, href)

                    key = (url, full_url)
                    if key in seen_links:
                        continue
                    seen_links.add(key)

                    is_internal = self.base_url in full_url

                    # Intentar obtener estado del enlace para registrar si está roto
                    status_code = None
                    is_broken = False
                    try:
                        # Rotar User-Agent Navigator para evitar bloqueos por UA
                        try:
                            self.session.headers.update({'User-Agent': random.choice(self.user_agents)})
                        except Exception:
                            pass

                        resp = self.session.head(full_url, timeout=5, allow_redirects=True)
                        status_code = resp.status_code

                        # Si HEAD falla o devuelve 400, intentar un GET corto como fallback
                        if status_code is None or status_code >= 400:
                            try:
                                resp_get = self.session.get(full_url, timeout=7, allow_redirects=True, stream=True)
                                # leer un fragmento para confirmar
                                _ = next(resp_get.iter_content(chunk_size=64), b'')
                                status_code = resp_get.status_code
                            except Exception:
                                # si GET también falla, mantenemos el estado actual
                                pass

                        if status_code is None or status_code >= 400:
                            is_broken = True
                            self.broken_links.append({
                                'source_url': url,
                                'broken_url': full_url,
                                'status_code': status_code if status_code is not None else 'Error/Timeout'
                            })
                    except Exception:
                        status_code = 'Error/Timeout'
                        is_broken = True
                        self.broken_links.append({
                            'source_url': url,
                            'broken_url': full_url,
                            'status_code': 'Error/Timeout'
                        })

                    # Guardar registro detallado
                    self.link_records.append({
                        'Source Page': url,
                        'Source Domain': urlparse(url).netloc,
                        'Target URL': full_url,
                        'Target Domain': urlparse(full_url).netloc,
                        'Tipo': 'Interno' if is_internal else 'Externo',
                        'Status Code': status_code,
                        'Roto': is_broken
                    })

                    # Encolar enlaces internos solo en el modo de análisis completo
                    if is_internal and not self.specific_urls:
                        if (self.is_valid_url(full_url) and 
                            full_url not in self.visited and 
                            full_url not in self.to_visit and
                            (self.max_pages == 0 or len(self.visited) < self.max_pages) and
                            self.is_running):
                            self.to_visit.append(full_url)
            
            self.results.append(page_data)
            
            if progress_callback:
                progress_data['completed'] = len(self.visited)
                elapsed_time = time.time() - progress_data['start_time']
                
                if progress_data['completed'] > 0:
                    avg_time_per_page = elapsed_time / progress_data['completed']
                    remaining_pages = progress_data['total'] - progress_data['completed']
                    estimated_time_remaining = avg_time_per_page * remaining_pages
                    
                    progress_callback(
                        f"✅ Completado: {url}\n"
                        f"   📊 Progreso: {progress_data['completed']}/{progress_data['total']} "
                        f"({progress_data['completed']/progress_data['total']*100:.1f}%)\n"
                        f"   ⏱️ Tiempo transcurrido: {elapsed_time:.0f}s\n"
                        f"   ⏳ Tiempo estimado restante: {estimated_time_remaining:.0f}s\n"
                        f"   📝 Word count: {page_data['Word Count']}",
                        progress_data
                    )
                else:
                    progress_callback(f"✅ Completado: {url}", progress_data)
            
            # Aplicar delay adaptativo basado en el dominio
            domain = urlparse(url).netloc
            time.sleep(self.get_domain_delay(domain))
            
        except requests.exceptions.Timeout:
            error_msg = f"⏰ Timeout analizando: {url}"
            if progress_callback:
                progress_callback(error_msg, progress_data)
            self.results.append({
                'URL': url,
                'Error': 'Timeout',
                'Status Code': 'Timeout'
            })
            
        except Exception as e:
            error_msg = f"❌ Error analizando {url}: {str(e)}"
            if progress_callback:
                progress_callback(error_msg, progress_data)
            self.results.append({
                'URL': url,
                'Error': str(e),
                'Status Code': 'Error'
            })
    
    def crawl_site(self, progress_callback=None, completion_callback=None):
        progress_data = {
            'start_time': time.time(),
            'total': self.max_pages if self.max_pages != 0 else (len(self.to_visit) if self.specific_urls else 0),
            'completed': 0
        }
        
        if self.max_pages == 0 and not self.specific_urls:
            # Para progreso mostrará "0" si es ilimitado
            if progress_callback:
                progress_callback("ℹ️ Máx. páginas = 0 (sin límite). El crawler recorrerá todo el dominio hasta agotarse.", progress_data)
        else:
            if progress_callback:
                progress_callback(f"📈 Límite de páginas: {self.max_pages}", progress_data)
        
        if progress_callback:
            if self.specific_urls:
                progress_callback(f"🚀 Iniciando análisis de {len(self.specific_urls)} URLs específicas", progress_data)
            else:
                progress_callback(f"🚀 Iniciando análisis completo de: {self.base_url}", progress_data)
            progress_callback(f"⏰ Delay entre requests: {self.delay}s", progress_data)
            progress_callback("="*50, progress_data)
        
        start_time = time.time()
        
        while self.to_visit and (self.max_pages == 0 or len(self.visited) < self.max_pages) and self.is_running:
            url = self.to_visit.popleft()
            
            # Solo analizar URLs que no han sido visitadas
            if url not in self.visited:
                # Marcar como visitada antes de analizar
                self.visited.add(url)
                # Actualizar el progreso
                progress_data['completed'] = len(self.visited)
                # Realizar el análisis
                self.crawl_page(url, progress_callback, progress_data)
            # Si la URL ya fue visitada la ignoramos
        
        end_time = time.time()
        total_time = end_time - start_time
        
        if progress_callback:
            progress_callback("="*50, progress_data)
            progress_callback(f"🎉 Análisis completado en {total_time:.2f} segundos", progress_data)
            progress_callback(f"📄 Páginas analizadas: {len(self.visited)}", progress_data)
            progress_callback(f"🔗 Enlaces rotos encontrados: {len(self.broken_links)}", progress_data)
            progress_callback(f"🔄 URLs redirigidas: {len(self.redirected_urls)}", progress_data)
        
        if completion_callback:
            completion_callback()

    # EXCEL
    def generate_report(self, progress_callback=None):
        if not self.results:
            if progress_callback:
                progress_callback("❌ No hay datos para generar el reporte")
            return None
        
        if progress_callback:
            progress_callback("📊 Generando reporte en Excel...")
        
        df = pd.DataFrame(self.results)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if self.specific_urls:
            default_filename = f"Analisis_URLs_Especificas_{timestamp}.xlsx"
        else:
            default_filename = f"Analisis_SEO_Completo_{timestamp}.xlsx"
        
        filename = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")],
            initialfile=default_filename
        )
        
        if not filename:
            return None
        
        try:
            with pd.ExcelWriter(filename, engine='openpyxl') as writer:
                successful_pages = [r for r in self.results if 'Error' not in r and r.get('Status Code') != 'Error']
                
                # Calcular agregados basados en image_records y link_records
                try:
                    img_df_all = pd.DataFrame(self.image_records) if self.image_records else pd.DataFrame()
                except Exception:
                    img_df_all = pd.DataFrame()

                try:
                    links_df_all = pd.DataFrame(self.link_records) if self.link_records else pd.DataFrame()
                except Exception:
                    links_df_all = pd.DataFrame()

                # Promedios calculados desde registros detallados
                promedio_imagenes = 0
                if not img_df_all.empty:
                    promedio_imagenes = img_df_all.groupby('Página Origen').size().mean()

                promedio_enlaces_internos = 0
                promedio_enlaces_externos = 0
                if not links_df_all.empty:
                    internals = links_df_all[links_df_all['Tipo'] == 'Interno'].groupby('Source Page').size()
                    externals = links_df_all[links_df_all['Tipo'] == 'Externo'].groupby('Source Page').size()
                    promedio_enlaces_internos = internals.mean() if not internals.empty else 0
                    promedio_enlaces_externos = externals.mean() if not externals.empty else 0

                summary_data = {
                    'Métrica': [
                        'Total Páginas Analizadas',
                        'Páginas Exitosas',
                        'Páginas con Error',
                        'Tiempo Total Análisis (s)',
                        'Imágenes Promedio por Página',
                        'Enlaces Internos Promedio',
                        'Enlaces Externos Promedio',
                        'Enlaces Rotos Totales',
                        'URLs Redirigidas',
                        'Word Count Promedio',
                        'Tipo Análisis',
                        'Dominio Analizado'
                    ],
                    'Valor': [
                        len(self.results),
                        len(successful_pages),
                        len([r for r in self.results if 'Error' in r or r.get('Status Code') == 'Error']),
                        # Tiempo total análisis (usamos sum de tiempos de página si existiera, sino 0)
                        0,
                        round(promedio_imagenes, 2) if promedio_imagenes is not None else 0,
                        round(promedio_enlaces_internos, 2) if promedio_enlaces_internos is not None else 0,
                        round(promedio_enlaces_externos, 2) if promedio_enlaces_externos is not None else 0,
                        len(self.broken_links),
                        len(self.redirected_urls),
                        round(df['Word Count'].mean(), 2) if not df.empty and 'Word Count' in df else 0,
                        'URLs Específicas' if self.specific_urls else 'Análisis Completo',
                        self.base_url
                    ]
                }
                pd.DataFrame(summary_data).to_excel(writer, sheet_name='Resumen SEO', index=False)
                
                if not df.empty:
                    df.to_excel(writer, sheet_name='Detalles por Página', index=False)
                
                # Construir lista de problemas (incluye de momento solo duplicados de Meta Titulos y H1)
                issues = []
                
                # Mapas para detectar duplicados
                title_map = defaultdict(list)
                h1_map = defaultdict(list)
                for r in self.results:
                    if 'Error' in r or r.get('Status Code') != 200:
                        continue
                    title = (r.get('Meta Titulo') or '').strip()
                    h1 = (r.get('H1') or '').strip()
                    if title:
                        title_map[title].append(r.get('URL'))
                    if h1:
                        h1_map[h1].append(r.get('URL'))
                
                # Agregar problemas por duplicados (Meta Titulo)
                for title, urls in title_map.items():
                    if len(urls) > 1:
                        for u in urls:
                            issues.append({'URL': u, 'Problema': f'Meta Título duplicado ({len(urls)} páginas)', 'Tipo': 'Meta Título', 'Gravedad': 'Media'})
                
                # Agregar problemas por duplicados (H1)
                for h1_text, urls in h1_map.items():
                    if len(urls) > 1:
                        for u in urls:
                            issues.append({'URL': u, 'Problema': f'H1 duplicado ({len(urls)} páginas)', 'Tipo': 'Encabezado H1', 'Gravedad': 'Media'})
                
                # Validaciones individuales por página
                # Preparar conteo de imágenes sin ALT por página desde image_records
                images_without_alt = {}
                try:
                    if hasattr(self, 'image_records') and self.image_records:
                        img_df_counts = pd.DataFrame(self.image_records)

                        # Asegurar columnas
                        if 'Página Origen' in img_df_counts.columns and '¿Tiene ALT?' in img_df_counts.columns:
                            grouped = img_df_counts.groupby('Página Origen')['¿Tiene ALT?'].apply(lambda s: (s == False).sum())
                            images_without_alt = grouped.to_dict()
                except Exception:
                    images_without_alt = {}

                for result in self.results:
                    if 'Error' not in result and result.get('Status Code') == 200:
                        # Encabezados
                        if result.get('Cantidad H1', 0) == 0:
                            issues.append({'URL': result['URL'], 'Problema': 'Sin H1', 'Tipo': 'Encabezado', 'Gravedad': 'Alta'})
                        elif result.get('Cantidad H1', 0) > 1:
                            issues.append({'URL': result['URL'], 'Problema': 'Múltiples H1', 'Tipo': 'Encabezado', 'Gravedad': 'Alta'})

                        # Meta Titulo checks
                        title_len = result.get('Longitud Meta Titulo', 0)
                        if title_len > 60:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Título muy largo ({title_len} chars)', 'Tipo': 'Meta Título', 'Gravedad': 'Media'})
                        elif 0 < title_len < 10:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Título muy corto ({title_len} chars)', 'Tipo': 'Meta Título', 'Gravedad': 'Alta'})
                        elif title_len == 0:
                            issues.append({'URL': result['URL'], 'Problema': 'Sin Meta Título', 'Tipo': 'Meta Título', 'Gravedad': 'Alta'})

                        # Meta Description checks
                        desc_len = result.get('Longitud Meta Description', 0)
                        if desc_len > 160:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Description muy larga ({desc_len} chars)', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})
                        elif desc_len < 50 and desc_len > 0:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Description muy corta ({desc_len} chars)', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})
                        elif desc_len == 0:
                            issues.append({'URL': result['URL'], 'Problema': 'Sin Meta Description', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})

                        # Imágenes sin alt (contadas a partir de image_records)
                        imgs_sin_alt = images_without_alt.get(result.get('URL'), 0)
                        if imgs_sin_alt and imgs_sin_alt > 0:
                            issues.append({'URL': result['URL'], 'Problema': f"{imgs_sin_alt} imágenes sin alt", 'Tipo': 'Imágenes', 'Gravedad': 'Media'})

                        # URL muy larga
                        if result.get('longitud_url', 0) > 115:
                            issues.append({'URL': result['URL'], 'Problema': f'URL muy larga ({result["longitud_url"]} chars)', 'Tipo': 'URL', 'Gravedad': 'Media'})
                
                if issues:
                    pd.DataFrame(issues).to_excel(writer, sheet_name='Problemas SEO', index=False)
                
                #Enlaces detallados
                if self.redirected_urls:
                    redirect_df = pd.DataFrame(self.redirected_urls)
                    redirect_df.to_excel(writer, sheet_name='Redirecciones', index=False)

             
                # Exportar hoja de imágenes SIN duplicados por (Página Origen, URL Imagen)
                if hasattr(self, 'image_records') and self.image_records:
                    try:
                        img_df = pd.DataFrame(self.image_records)
                        img_df = img_df.drop_duplicates(subset=['Página Origen', 'URL Imagen'])
                        img_df.to_excel(writer, sheet_name='Imágenes', index=False)
                    except Exception:
                        pass

                # Hoja con lista detallada de enlaces
                try:
                    if hasattr(self, 'link_records') and self.link_records:
                        links_df = pd.DataFrame(self.link_records)
                        cols = ['Source Page', 'Source Domain', 'Target URL', 'Target Domain', 'Tipo', 'Status Code', 'Roto']
                        cols_present = [c for c in cols if c in links_df.columns]
                        links_df = links_df[cols_present]
                        links_df.to_excel(writer, sheet_name='Enlaces Detallados', index=False)
                except Exception:
                    pass

                # Hoja con lista de imágenes
                try:
                    if hasattr(self, 'image_records') and self.image_records:
                        img_df = pd.DataFrame(self.image_records)
                        cols = ['Página Origen', 'URL Imagen', '¿Tiene ALT?', 'ALT']
                        cols_present = [c for c in cols if c in img_df.columns]
                        img_df = img_df[cols_present]
                        img_df.to_excel(writer, sheet_name='Imágenes', index=False)
                except Exception:
                    pass
            
            if progress_callback:
                progress_callback(f"💾 Reporte guardado como: {filename}")
            
            return filename
            
        except Exception as e:
            if progress_callback:
                progress_callback(f"❌ Error al guardar el reporte: {str(e)}")
            return None

#INTERFAZ GRAFICA CON TKINTER

class SEOSpiderGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Herramienta SEO Spider - Analizador de Sitios Web BTS")
        
        # Configurar tamaño inicial y mínimo
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        initial_width = min(1000, screen_width - 100)
        initial_height = min(700, screen_height - 100)
        self.initial_height = initial_height
        
        self.root.geometry(f"{initial_width}x{initial_height}")
        self.root.minsize(800, 500)
        
        # Configurar grid principal
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        
        self.analyzer = None
        self.is_analyzing = False
        
        self.setup_ui()
    
    def setup_ui(self):
        """Configurar interfaz completamente responsiva usando PanedWindow vertical"""
        # Frame principal
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky="nsew")
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(0, weight=1)
        
        # Paned window vertical (top: notebook, bottom: progreso + botones + log)
        paned = tk.PanedWindow(main_frame, orient=tk.VERTICAL)
        paned.grid(row=0, column=0, sticky="nsew")
        
        # Top container (notebook)
        top_container = ttk.Frame(paned)
        top_container.columnconfigure(0, weight=1)
        top_container.rowconfigure(0, weight=1)
        
        # Bottom container (progreso, botones, log)
        bottom_container = ttk.Frame(paned)
        bottom_container.columnconfigure(0, weight=1)
        
        paned.add(top_container)
        paned.add(bottom_container)
        
        # Crear notebook dentro del top_container
        self.notebook = ttk.Notebook(top_container)
        self.notebook.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        
        # Pestañas
        self.full_analysis_frame = ttk.Frame(self.notebook)
        self.specific_urls_frame = ttk.Frame(self.notebook)
        
        self.notebook.add(self.full_analysis_frame, text='Análisis Completo')
        self.notebook.add(self.specific_urls_frame, text='URLs Específicas')
        
        # Configurar las pestañas
        self.setup_full_analysis_tab()
        self.setup_specific_urls_tab()
        
        # Área de progreso (dentro de bottom_container)
        self.setup_progress_area(bottom_container)
        
        # Área de botones (bottom_container)
        self.setup_buttons_area(bottom_container)
        
        # Área de log (bottom_container)
        self.setup_log_area(bottom_container)
        
        # Intentar posicionar la división de la parte inferior
        try:
            self.root.update_idletasks()
            desired_y = int(self.initial_height * 0.55)
            paned.sash_place(0, 0, desired_y)
        except Exception:
            # si falla no es crítico, paned seguirá con la división por defecto establecida
            pass
    
    def setup_full_analysis_tab(self):
        """Configurar pestaña de análisis completo"""
        # Configurar grid
        self.full_analysis_frame.columnconfigure(0, weight=1)
        for i in range(5):
            self.full_analysis_frame.rowconfigure(i, weight=0)
        self.full_analysis_frame.rowconfigure(4, weight=1)
        
        # Título
        title_label = ttk.Label(self.full_analysis_frame, 
                               text="Análisis Completo del Sitio", 
                               font=('Arial', 12, 'bold'))
        title_label.grid(row=0, column=0, sticky="w", pady=(0, 15))
        
        # URL
        url_frame = ttk.Frame(self.full_analysis_frame)
        url_frame.grid(row=1, column=0, sticky="ew", pady=5)
        url_frame.columnconfigure(1, weight=1)
        
        ttk.Label(url_frame, text="URL del sitio:").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.url_entry = ttk.Entry(url_frame)
        self.url_entry.grid(row=0, column=1, sticky="ew")
        self.url_entry.insert(0, "https://")
        
        # Configuración
        config_frame = ttk.Frame(self.full_analysis_frame)
        config_frame.grid(row=2, column=0, sticky="ew", pady=10)
        config_frame.columnconfigure(1, weight=1)
        config_frame.columnconfigure(3, weight=1)
        
        # Maximo de páginas
        ttk.Label(config_frame, text="Máx. páginas (0 = sin límite):").grid(row=0, column=0, sticky="w", padx=(0, 5))
        self.max_pages_var = tk.StringVar(value="10")
        # permitir 0 ahora
        max_pages_spin = ttk.Spinbox(config_frame, from_=0, to=10000, 
                                    textvariable=self.max_pages_var, width=8)
        max_pages_spin.grid(row=0, column=1, sticky="w", padx=(0, 20))
        
        #Delay
        ttk.Label(config_frame, text="Delay (seg):").grid(row=0, column=2, sticky="w", padx=(0, 5))
        self.delay_var = tk.StringVar(value="1")
        delay_spin = ttk.Spinbox(config_frame, from_=0.1, to=10, increment=0.1,
                                textvariable=self.delay_var, width=8)
        delay_spin.grid(row=0, column=3, sticky="w")
        
        # Botón Analizar Completo
        self.analyze_button = ttk.Button(self.full_analysis_frame,
                                        text="Iniciar Análisis Completo",
                                        command=self.start_full_analysis)
        self.analyze_button.grid(row=3, column=0, pady=15)
        
        # Espacio flexible
        ttk.Frame(self.full_analysis_frame).grid(row=4, column=0, sticky="nsew")
    
    def setup_specific_urls_tab(self):
        """Configurar pestaña de URLs específicas"""
        # Configurar grid
        self.specific_urls_frame.columnconfigure(0, weight=1)
        self.specific_urls_frame.rowconfigure(1, weight=1) 
        
        # Título
        title_label = ttk.Label(self.specific_urls_frame,
                               text="Análisis de URLs Específicas",
                               font=('Arial', 12, 'bold'))
        title_label.grid(row=0, column=0, sticky="w", pady=(0, 10))
        
        # Frame para área de texto
        text_container = ttk.Frame(self.specific_urls_frame)
        text_container.grid(row=1, column=0, sticky="nsew", pady=5)
        text_container.columnconfigure(0, weight=1)
        text_container.rowconfigure(1, weight=1)
        
        # Etiqueta
        ttk.Label(text_container, 
                 text="Ingresa las URLs a analizar (una por línea):").grid(row=0, column=0, sticky="w", pady=(0, 5))
        
        # Área de texto con scrollbar en un frame contenedor
        text_frame = ttk.Frame(text_container)
        text_frame.grid(row=1, column=0, sticky="nsew")
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)
        
        # Crear el widget Text con scrollbar
        self.urls_text = tk.Text(text_frame)  # Eliminamos wrap=tk.WORD para mejor manejo de URLs muy largas
        scrollbar = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self.urls_text.yview)
        self.urls_text.configure(yscrollcommand=scrollbar.set)
        
        # Configurar grid del texto y scrollbar
        self.urls_text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        
        # Configuración
        config_frame = ttk.Frame(self.specific_urls_frame)
        config_frame.grid(row=2, column=0, sticky="ew", pady=10)
        config_frame.columnconfigure(1, weight=1)
        
        #Delay
        ttk.Label(config_frame, text="Delay (seg):").grid(row=0, column=0, sticky="w", padx=(0, 5))
        self.specific_delay_var = tk.StringVar(value="1")
        specific_delay_spin = ttk.Spinbox(config_frame, from_=0.1, to=10, increment=0.1,
                                         textvariable=self.specific_delay_var, width=8)
        specific_delay_spin.grid(row=0, column=1, sticky="w")
        
        # Frame para botones
        buttons_frame = ttk.Frame(self.specific_urls_frame)
        buttons_frame.grid(row=3, column=0, pady=10)
        
        # Botón Analizar Especificas
        self.specific_analyze_button = ttk.Button(buttons_frame,
                                                text="Analizar URLs Específicas",
                                                command=self.start_specific_analysis)
        self.specific_analyze_button.pack(side=tk.LEFT, padx=(0, 10))
        
        # Botón Limpiar campo de URLs
        self.clear_urls_button = ttk.Button(buttons_frame,
                                          text="Limpiar URLs",
                                          command=self.clear_specific_urls)
        self.clear_urls_button.pack(side=tk.LEFT)
    
    def clear_specific_urls(self):
        """Limpia el área de texto de URLs específicas"""
        self.urls_text.delete(1.0, tk.END)
    
    def setup_progress_area(self, parent):
        """Configurar área de progreso"""
        progress_frame = ttk.Frame(parent, padding=(0,6))
        progress_frame.grid(row=0, column=0, sticky="ew", pady=2)
        progress_frame.columnconfigure(0, weight=1)
        
        self.progress_label = ttk.Label(progress_frame, text="Listo para analizar")
        self.progress_label.grid(row=0, column=0, sticky="w")
        
        self.progress = ttk.Progressbar(progress_frame, mode='determinate')
        self.progress.grid(row=1, column=0, sticky="ew", pady=2)
    
    def setup_buttons_area(self, parent):
        """Configurar área de botones"""
        button_frame = ttk.Frame(parent)
        button_frame.grid(row=1, column=0, sticky="w", pady=5)
        
        self.stop_button = ttk.Button(button_frame, 
                                     text="Detener Análisis", 
                                     command=self.stop_analysis,
                                     state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=(0, 10))
        
        self.export_button = ttk.Button(button_frame,
                                       text="Exportar Excel",
                                       command=self.export_report,
                                       state=tk.DISABLED)
        self.export_button.pack(side=tk.LEFT)
    
    def setup_log_area(self, parent):
        """Configurar área de log"""
        log_frame = ttk.Frame(parent)
        log_frame.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(1, weight=1)
        
        ttk.Label(log_frame, text="Log de Actividad:").grid(row=0, column=0, sticky="w")
        
        # Frame para el texto del log con peso en la fila
        parent.rowconfigure(2, weight=1)
        
        # Frame para el texto del log
        log_text_frame = ttk.Frame(log_frame)
        log_text_frame.grid(row=1, column=0, sticky="nsew", pady=5)
        log_text_frame.columnconfigure(0, weight=1)
        log_text_frame.rowconfigure(0, weight=1)
        
        self.log_text = tk.Text(log_text_frame, wrap=tk.WORD)  # Eliminamos height fijo
        log_scrollbar = ttk.Scrollbar(log_text_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scrollbar.set)
        
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scrollbar.grid(row=0, column=1, sticky="ns")
    
    def start_full_analysis(self):
        """Iniciar el análisis completo"""
        url = self.url_entry.get().strip()
        
        if not url or url == "https://":
            messagebox.showerror("Error", "Por favor, ingresa una URL válida")
            return
        
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
            self.url_entry.delete(0, tk.END)
            self.url_entry.insert(0, url)
        
        try:
            max_pages = int(self.max_pages_var.get())
            delay = float(self.delay_var.get())
        except ValueError:
            messagebox.showerror("Error", "Por favor, ingresa valores válidos para páginas y delay")
            return
        
        self.start_analysis(url, max_pages, delay)
    
    def start_specific_analysis(self):
        """Iniciar el análisis de URLs específicas"""
        urls_text = self.urls_text.get(1.0, tk.END).strip()
        if not urls_text:
            messagebox.showerror("Error", "Por favor, ingresa al menos una URL")
            return
        
        urls = [url.strip() for url in urls_text.split('\n') if url.strip()]
        
        valid_urls = []
        for url in urls:
            if not url.startswith(('http://', 'https://')):
                url = 'https://' + url
            valid_urls.append(url)
        
        base_url = valid_urls[0]
        max_pages = len(valid_urls)
        delay = float(self.specific_delay_var.get())
        
        self.start_analysis(base_url, max_pages, delay, specific_urls=valid_urls)
    
    def start_analysis(self, base_url, max_pages, delay, specific_urls=None):
        """Iniciar el análisis (común para ambos modos)"""
        self.log_text.delete(1.0, tk.END)
        
        self.is_analyzing = True
        self.analyze_button.config(state=tk.DISABLED)
        self.specific_analyze_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.export_button.config(state=tk.DISABLED)
        
        # Ajustes si max_pages == 0 lo dejamos como sin limite
        self.progress['maximum'] = max_pages if max_pages != 0 else self.progress['maximum'] or 1
        self.progress['value'] = 0
        self.progress_label.config(text=f"Preparando análisis... (0/{max_pages} - 0%)" if max_pages != 0 else "Preparando análisis... (sin límite)")
        
        self.analyzer = SEOAnalyzer(base_url, max_pages, delay, specific_urls)
        
        thread = threading.Thread(target=self.run_analysis)
        thread.daemon = True
        thread.start()
    
    def run_analysis(self):
        """Ejecutar el análisis en el hilo separado"""
        self.analyzer.crawl_site(
            progress_callback=self.update_progress,
            completion_callback=self.analysis_complete
        )
    
    def update_progress(self, message, progress_data=None):
        """Actualizar el progreso y el log"""
        self.log_message(message)
        
        if progress_data and 'completed' in progress_data and 'total' in progress_data:
            completed = progress_data['completed']
            total = progress_data['total']
            
            if total and total > 0:
                percentage = (completed / total) * 100
                self.progress['value'] = completed
                self.progress_label.config(text=f"Progreso: {completed}/{total} ({percentage:.1f}%)")
            else:
                # Modo ilimitado: mostrar solo contadores de completados
                self.progress_label.config(text=f"Progreso: {completed} páginas analizadas (sin límite)")
                self.progress['value'] = completed
    
    def analysis_complete(self):
        """Callback cuando el análisis se completa"""
        self.is_analyzing = False
        self.root.after(0, self.finish_analysis)
    
    def finish_analysis(self):
        """Finalizar el análisis en el hilo principal"""
        try:
            self.progress['value'] = self.progress['maximum']
        except Exception:
            pass
        self.analyze_button.config(state=tk.NORMAL)
        self.specific_analyze_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.export_button.config(state=tk.NORMAL)
        
        self.progress_label.config(text="Análisis completado ✓")
        self.log_message("✅ Análisis completado. Puedes exportar el reporte en un Excel.")
    
    def stop_analysis(self):
        """Detener el análisis"""
        if self.analyzer and self.is_analyzing:
            self.analyzer.stop_crawling()
            self.is_analyzing = False
            self.analyze_button.config(state=tk.NORMAL)
            self.specific_analyze_button.config(state=tk.NORMAL)
            self.stop_button.config(state=tk.DISABLED)
            self.log_message("⏹️ Análisis detenido por el usuario")
    
    def log_message(self, message):
        """Añadir mensaje al log"""
        self.log_text.insert(tk.END, f"{message}\n")
        self.log_text.see(tk.END)
        self.root.update_idletasks()
    
    def export_report(self):
        """Exportar reporte a Excel"""
        if self.analyzer and self.analyzer.results:
            filename = self.analyzer.generate_report(progress_callback=self.log_message)
            if filename:
                messagebox.showinfo("Éxito", f"Reporte guardado como:\n{filename}")
                folder_path = os.path.dirname(filename)
                if os.path.exists(folder_path):
                    try:
                        os.startfile(folder_path)
                    except Exception:
                        pass
        else:
            messagebox.showwarning("Advertencia", "No hay datos para exportar. Ejecuta un análisis primero.")

def main():
    root = tk.Tk()
    app = SEOSpiderGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()