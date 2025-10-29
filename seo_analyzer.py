"""
Módulo principal del analizador SEO.
Contiene la lógica de análisis y rastreo de sitios web.
"""

import os
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from collections import deque, defaultdict, Counter
import time
import pandas as pd
import re
from datetime import datetime
import random
from concurrent.futures import ThreadPoolExecutor
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from tkinter import filedialog
import traceback

class SEOAnalyzer:
    """
    Analizador SEO para sitios web.
    Realiza análisis completos o de URLs específicas, recopilando métricas SEO.
    Incluye soporte para evasión de detección mediante undetected-playwright-patch.
    """

    def __init__(self, base_url, max_pages=10, delay=1, specific_urls=None, analyze_links=True, analyze_images=True, force_playwright=False, headless_mode=False, post_load_wait=0):
        # Configuración de timeouts
        self.connect_timeout = 18
        self.read_timeout = 43
        self.total_timeout = 48
        self.link_timeout = 7
        
        # Contadores para elementos repetidos (header/footer)
        self.link_frequency = {}
        self.header_footer_links = set()
        self.image_frequency = {}
        self.header_footer_images = set()
        
        self.base_url = base_url
        self.max_pages = max_pages  # 1 => búsquedas ilimitadas
        self.delay = delay
        self.specific_urls = specific_urls
        self.visited = set()
        self.to_visit = deque([base_url])
        self.results = []
        self.is_running = True
        self.broken_links = []
        self.redirected_urls = []
        self.url_structure = defaultdict(list)
        
        # Opciones de análisis
        self.analyze_links = analyze_links
        self.analyze_images = analyze_images
        # Force Playwright render for every page (useful for debugging or when heuristics fail)
        self.force_playwright = force_playwright
        # Modo headless para Playwright (útil si el site bloquea navegadores headless)
        self.headless_mode = headless_mode
        # Espera adicional después de cargar la página
        self.post_load_wait = post_load_wait
        
        if self.specific_urls:
            self.to_visit = deque(self.specific_urls)
            self.max_pages = len(self.specific_urls)
        
        self._setup_session()
        
        # Registros detallados
        self.link_records = []
        self.image_records = []
    
    def _setup_session(self):
        """Configura la sesión HTTP con retry strategy y headers."""
        # Configuración de sesión
        self.session = requests.Session()
        
        # Lista de User-Agents para rotar
        self.user_agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:116.0) Gecko/20100101 Firefox/116.0',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Safari/605.1.15'
        ]
        
        # Configurar retry strategy
        retry_strategy = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "HEAD"],
            raise_on_status=False
        )
        
        # Configurar adaptador HTTP
        adapter = HTTPAdapter(
            max_retries=retry_strategy,
            pool_connections=10,
            pool_maxsize=20
        )
        
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        
        # Headers por defecto
        self.session.headers.update({
            'User-Agent': random.choice(self.user_agents),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        })
        
        # Control de delays
        self.min_delay = 0.3
        self.max_delay = float(self.delay)
        self.current_delay = self.min_delay
        self.response_times = []
        self.max_response_times = 40
        
        # Configuración de procesamiento por lotes
        self.batch_size = 10
        self.domain_delays = {}
        
    def stop_crawling(self):
        """Detiene el proceso de crawling."""
        self.is_running = False
        
    def get_request_headers(self):
        """Obtiene headers para una petición con User-Agent rotado."""
        headers = dict(self.session.headers)
        try:
            headers['User-Agent'] = random.choice(self.user_agents)
        except Exception:
            pass
        return headers
        
    def is_same_domain(self, url1, url2):
        """Compara si dos URLs pertenecen al mismo dominio, ignorando subdominio www."""
        try:
            parsed1 = urlparse(url1.lower())
            parsed2 = urlparse(url2.lower())
            
            # Extraer dominio base ignorando www
            domain1 = parsed1.netloc.replace('www.', '')
            domain2 = parsed2.netloc.replace('www.', '')
            
            return domain1 == domain2
        except Exception:
            return False

    def is_valid_url(self, url):
        """Valida si una URL debe ser analizada."""
        try:
            parsed = urlparse(url)
            if not parsed.netloc:  # Si no tiene dominio, no es válida
                return False
                
            # Comprobar si es del mismo dominio usando la nueva función
            if not self.is_same_domain(url, self.base_url):
                return False
                
            # Verificar extensiones excluidas
            excluded_extensions = ['.pdf', '.jpg', '.jpeg', '.png', '.gif', '.doc', '.docx', 
                                '.zip', '.rar', '.mp4', '.avi', '.mp3', '.css', '.js', '.ico']
            if any(url.lower().endswith(ext) for ext in excluded_extensions):
                return False
                
            # Verificar protocolos no válidos
            invalid_protocols = ['mailto:', 'tel:', 'javascript:', 'data:', 'ftp:']
            if any(url.lower().startswith(proto) for proto in invalid_protocols):
                return False
                
            return True
        except Exception:
            return False
        
    def analyze_url_structure(self, url):
        """Analiza la estructura de una URL."""
        return {
            'longitud_url': len(url)
        }
        
    def add_url_to_queue(self, url, source_url=None, reason=None):
        """Añade una URL a la cola si cumple los criterios."""
        if (not self.specific_urls and 
            self.is_same_domain(url, self.base_url) and 
            url not in self.visited and 
            url not in self.to_visit and 
            self.is_valid_url(url) and 
            self.is_running):
            self.to_visit.append(url)
            if hasattr(self, 'log_message') and reason:
                try:
                    self.log_message(f"🔗 Nueva URL ({reason}): {url}")
                except Exception:
                    pass
            return True
        return False

    def extract_seo_data(self, url, soup, response, progress_callback=None, progress_data=None):
        """Extrae datos SEO de una página."""
        start_time = time.time()

        try:
            data = {
                'URL': url,
                'Status Code': getattr(response, 'status_code', 'Unknown'),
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

            # Analizar estructura de URL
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

            # Longitudes
            data['Longitud Meta Titulo'] = len(title_text)
            data['Longitud Meta Description'] = len(desc_text)

            # H2
            h2_tags = soup.find_all('h2')
            h2_texts = [h2.get_text().strip() for h2 in h2_tags if h2.get_text().strip()]
            data['H2'] = ' | '.join(h2_texts)

            # Texto y palabras clave
            text_content = soup.get_text(separator=' ')
            words = re.findall(r'\b\w+\b', text_content.lower())
            data['Word Count'] = len(words)

            # Palabras clave (top 10 sin stopwords)
            stop_words = {'el', 'la', 'de', 'que', 'y', 'en', 'un', 'es', 'se', 'no', 'te', 'lo', 'le', 'da', 'su', 'al', 'como', 'más', 'pero', 'sus', 'ya', 'o', 'este', 'sí', 'por', 'qué', 'para', 'está', 'si','con', 'los', 'las', 'del', 'una', 'cookies', 'coockies', 'será'}
            word_freq = Counter(words)
            content_words = {word: count for word, count in word_freq.items() if word not in stop_words and len(word) > 3}
            top_keywords = [k for k, v in Counter(content_words).most_common(10)]
            data['Palabras Clave'] = ', '.join(top_keywords)

            # Canonical
            canonical = soup.find('link', rel='canonical')
            if canonical:
                canonical_href = canonical.get('href', '')
                if canonical_href:
                    full_canonical = urljoin(url, canonical_href)
                    data['Canonical'] = full_canonical
                    self.add_url_to_queue(full_canonical, url, "canonical")

            # Robots
            robots = soup.find('meta', attrs={'name': 'robots'})
            if robots:
                data['Robots'] = robots.get('content', '')

            # Hreflang y URLs alternativas
            hreflangs = []
            try:
                # Buscar hreflang en link/meta tags con rel=alternate
                for link in soup.find_all('link', rel=lambda v: v and 'alternate' in str(v).lower()):
                    lang = link.get('hreflang')
                    href = link.get('href')
                    if lang and href:
                        full_href = urljoin(url, href)
                        hreflangs.append(f"{lang}:{full_href}")
                        self.add_url_to_queue(full_href, url, f"hreflang {lang}")

                # Buscar también en meta tags (por si está representado allí)
                for meta in soup.find_all('meta'):
                    if meta.get('hreflang') and meta.get('content'):
                        lang = meta.get('hreflang')
                        href = meta.get('content')
                        full_href = urljoin(url, href)
                        hreflangs.append(f"{lang}:{full_href}")
                        self.add_url_to_queue(full_href, url, f"hreflang {lang}")

                # Buscar en el header HTTP (Link)
                link_header = getattr(response, 'headers', {}) or {}
                link_header_value = link_header.get('link', '')
                if link_header_value:
                    matches = re.finditer(r'<([^>]+)>;\s*rel="alternate";\s*hreflang="([^"]+)"', link_header_value)
                    for match in matches:
                        href, lang = match.groups()
                        full_href = urljoin(url, href)
                        hreflangs.append(f"{lang}:{full_href}")
                        self.add_url_to_queue(full_href, url, f"header hreflang {lang}")

            except Exception as e:
                # Loggear pero no detener la extracción por errores en hreflang
                try:
                    if hasattr(self, 'log_message'):
                        self.log_message(f"⚠️ Error procesando hreflang: {str(e)}")
                except Exception:
                    pass

            data['Hreflang'] = ', '.join(hreflangs)

            return data

        except Exception as e:
            tb = traceback.format_exc()
            msg = f"⚠️ Excepción en extract_seo_data para {url}: {str(e)}\n{tb}"
            try:
                if progress_callback:
                    progress_callback(msg, progress_data)
                elif hasattr(self, 'log_message'):
                    self.log_message(msg)
            except Exception:
                pass
            # Devolver un registro de error para que el crawler no se detenga
            return {
                'URL': url,
                'Error': str(e),
                'Traceback': tb,
                'Status Code': 'Error'
            }
        
    def adjust_delay(self, response_time, domain):
        """Ajusta el delay basado en tiempo de respuesta y dominio."""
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
        """Obtiene el delay actual para un dominio."""
        return self.domain_delays.get(domain, self.min_delay)
        
    def check_broken_links(self, url, links):
        """Versión optimizada que procesa enlaces en lotes y evita repeticiones."""
        from urllib.parse import urlparse
        from concurrent.futures import ThreadPoolExecutor
        import time
        
        def check_single_link(link_data):
            link, source_url = link_data
            try:
                href = link.get('href', '')
                if not href:
                    return None
                    
                # Convertir a URL absoluta
                if not href.startswith(('http://', 'https://')):
                    href = urljoin(source_url, href)
                    
                if not href.startswith('http'):
                    return None

                # Verificar estado del enlace
                try:
                    # Intento HEAD primero
                    response = self.session.head(href, timeout=5, allow_redirects=True)
                except Exception:
                    try:
                        # Fallback a GET
                        response = self.session.get(href, timeout=7, allow_redirects=True, stream=True)
                        next(response.iter_content(chunk_size=64), None)
                    except Exception:
                        response = None
                
                status_code = getattr(response, 'status_code', None)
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
                
        # Procesar enlaces en lotes pequeños
        link_batches = []
        batch = []
        for link in links[:30]:  # Limitamos a 30 enlaces por página
            batch.append((link, url))
            if len(batch) >= 5:  # Lotes más pequeños de 5 enlaces
                link_batches.append(batch)
                batch = []
        if batch:
            link_batches.append(batch)
            
        broken_count = 0
        # Procesar cada lote en paralelo
        with ThreadPoolExecutor(max_workers=3) as executor:
            for batch in link_batches:
                results = list(executor.map(check_single_link, batch))
                broken_links = [r for r in results if r is not None]
                self.broken_links.extend(broken_links)
                broken_count += len(broken_links)
                
        return broken_count
        
    def crawl_page(self, url, progress_callback=None, progress_data=None):
        """Analiza una página web y extrae datos SEO."""
        try:
            if not self.is_running:
                return
                
            if progress_callback:
                progress_callback(f"🔍 Analizando: {url}", progress_data)

            # Helper de logging seguro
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
                    
                        # Variables de control
            response = None
            soup = None
            used_playwright = False
            
            # 1. Primer intento: Request normal con requests
            try:
                safe_log(f"🌐 Iniciando request a {url}")
                start_time = time.time()
                response = self.session.get(url, timeout=30, allow_redirects=True)
                elapsed = time.time() - start_time
                safe_log(f"⏱️ Tiempo de respuesta: {elapsed:.2f}s ({len(response.content)} bytes)")
                safe_log(f"📡 Status Code: {response.status_code}")
                
                # Si el request es exitoso y hay contenido suficiente, intentamos procesar la respuesta
                if response.status_code == 200 and len(response.content) > 500:
                    safe_log("✅ Request normal exitoso")
                    soup = BeautifulSoup(response.content, 'html.parser')
                    
                    # Extraer los datos SEO inicialmente
                    page_data = self.extract_seo_data(url, soup, response, progress_callback, progress_data)
                    
                    # Verificar si necesitamos renderizado JavaScript
                    needs_js = False
                    text_len = len(soup.get_text(strip=True) or '')
                    scripts_count = len(soup.find_all('script'))
                    title_tag = soup.find('title')
                    h1_tags = soup.find_all('h1')
                    title_text = title_tag.get_text().strip() if title_tag and title_tag.get_text() else ''
                    
                    # Indicadores de contenido dinámico
                    dynamic_tokens = [
                        'data-reactroot', 'id="__next"', 'window.__INITIAL_STATE__',
                        'application/json+ld', 'data-vue', 'ng-app', 'class="spa"', 
                        'id="app"', 'id="root"', 'render('
                    ]
                    
                    raw_html = response.text.lower()
                    
                    # Verificar si es una SPA o necesita renderizado
                    if (text_len < 200 or  # Poco contenido de texto
                        (not title_text or len(title_text) < 5) or  # Sin título o muy corto
                        len(h1_tags) == 0 or  # Sin H1
                        (text_len < 400 and scripts_count > 2) or  # Muchos scripts, poco texto
                        any(token in raw_html for token in dynamic_tokens)):  # Tokens de SPA
                        needs_js = True
                    
                    # Si el contenido es suficiente y no parece necesitar JS, usamos esta respuesta
                    if not needs_js and not self.force_playwright:
                        safe_log("✅ Contenido estático suficiente, no se requiere renderizado JavaScript")
                        self.results.append(page_data)
                        
                        # Procesar enlaces dependiendo de la configuración
                        if self.analyze_links:
                            links = soup.find_all('a', href=True)
                            _ = self.check_broken_links(url, links)

                            # Procesar enlaces detallados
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

                                # Verificar si es interno o externo
                                is_internal = self.is_same_domain(full_url, self.base_url)

                                # Registro detallado del enlace
                                self.link_records.append({
                                    'Source Page': url,
                                    'Source Domain': urlparse(url).netloc,
                                    'Target URL': full_url,
                                    'Target Domain': urlparse(full_url).netloc,
                                    'Tipo': 'Interno' if is_internal else 'Externo',
                                    'Status Code': None,  # Se actualizará si es necesario
                                    'Roto': False
                                })

                                # Añadir enlaces internos a la cola si corresponde
                                if (is_internal and not self.specific_urls and
                                    self.is_valid_url(full_url) and 
                                    full_url not in self.visited and 
                                    full_url not in self.to_visit):
                                    
                                    if self.max_pages == 1 or len(self.visited) + len(self.to_visit) < self.max_pages:
                                        self.to_visit.append(full_url)
                                        safe_log(f"➕ URL añadida a la cola: {full_url}")
                        else:
                            # Si no se analizan enlaces, solo recolectar URLs para navegación
                            links = soup.find_all('a', href=True)
                            for link in links:
                                href = link.get('href', '').strip()
                                if not href:
                                    continue
                                full_url = urljoin(url, href)
                                
                                if (self.is_same_domain(full_url, self.base_url) and 
                                    self.is_valid_url(full_url) and 
                                    full_url not in self.visited and 
                                    full_url not in self.to_visit):
                                    
                                    if self.max_pages == 1 or len(self.visited) + len(self.to_visit) < self.max_pages:
                                        self.to_visit.append(full_url)
                                        safe_log(f"➕ URL añadida a la cola: {full_url}")

                        # Procesar imágenes si está habilitado
                        if self.analyze_images:
                            seen_imgs = set()
                            for img in soup.find_all('img'):
                                # Obtener URL de la imagen
                                img_src = None
                                for attr in ['src', 'data-src', 'data-srcset', 'srcset']:
                                    val = img.get(attr, '').strip()
                                    if val:
                                        if attr in ['srcset', 'data-srcset']:
                                            try:
                                                val = val.split(',')[0].strip().split(' ')[0]
                                            except Exception:
                                                continue
                                        img_src = val
                                        break

                                # Buscar en background-image si no hay src
                                if not img_src:
                                    style = img.get('style', '')
                                    if 'background-image' in style.lower():
                                        try:
                                            match = re.search(r'url\([\'"]?(.*?)[\'"]?\)', style)
                                            if match:
                                                img_src = match.group(1)
                                        except Exception:
                                            pass

                                if not img_src:
                                    continue

                                # Convertir a URL absoluta
                                try:
                                    img_url = urljoin(url, img_src)
                                    if not any(img_url.startswith(proto) for proto in ['http://', 'https://', 'data:']):
                                        continue
                                except Exception:
                                    continue

                                if img_url in seen_imgs:
                                    continue
                                seen_imgs.add(img_url)

                                if img_url in self.header_footer_images:
                                    continue

                                self.image_frequency[img_url] = self.image_frequency.get(img_url, 0) + 1

                                # Si la imagen aparece frecuentemente, considerarla parte del header/footer
                                if len(self.visited) > 5 and self.image_frequency[img_url] > len(self.visited) * 0.8:
                                    self.header_footer_images.add(img_url)
                                    continue

                                # Analizar atributos de la imagen
                                alt_text = img.get('alt', '')
                                img_title = img.get('title', '')

                                # Añadir a registros de imágenes
                                self.image_records.append({
                                    'Página Origen': url,
                                    'URL Imagen': img_url,
                                    '¿Tiene Title?': bool(img_title),
                                    'Title': img_title,
                                    '¿Tiene ALT?': bool(alt_text),
                                    'ALT': alt_text,
                                    'Tipo Imagen': self._get_image_type(img_url),
                                    'Peso': 'Pendiente',  # Se actualizará si es necesario
                                    'Estado': 'Pendiente'
                                })
                        
                        return
                        
                    safe_log("⚠️ Se detectó necesidad de renderizado JavaScript")
                    
            except Exception as e:
                safe_log(f"⚠️ Request normal falló: {str(e)}")
            
            # 2. Segundo intento: Usar Playwright para JavaScript rendering
            safe_log("🎭 Intentando con Playwright para renderizado JavaScript")
            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    browser = None
                    context = None
                    page = None
                    try:
                        browser = p.chromium.launch(
                            headless=getattr(self, 'headless_mode', True)
                        )
                        
                        # Configurar contexto del navegador
                        context = browser.new_context(
                            user_agent=self.session.headers.get('User-Agent'),
                            viewport={'width': 1280, 'height': 800},
                            ignore_https_errors=True
                        )
                        page = context.new_page()
                        page.set_default_navigation_timeout(30000)

                        # Intentar cargar la página
                        response = page.goto(url, wait_until='load')
                        
                        # Esperar por contenido relevante
                        try:
                            page.wait_for_selector('h1, title', timeout=5000)
                        except Exception:
                            page.wait_for_timeout(1500)

                        # Espera adicional si se configuró
                        if self.post_load_wait > 0:
                            safe_log(f"⏳ Esperando {self.post_load_wait}s adicionales...")
                            page.wait_for_timeout(self.post_load_wait * 1000)

                        # Obtener contenido renderizado
                        rendered = page.content()
                        
                        if rendered:
                            class PlaywrightResponse:
                                status_code = 200
                                headers = {}
                                content = rendered.encode('utf-8')

                            soup = BeautifulSoup(rendered, 'html.parser')
                            response = PlaywrightResponse()
                            used_playwright = True
                            safe_log(f"✅ Renderizado con Playwright completado")

                    finally:
                        if context:
                            context.close()
                        if browser:
                            browser.close()
                            
            except ImportError:
                safe_log("⚠️ Playwright no está instalado. Instala 'playwright' y ejecuta 'playwright install'")
            except Exception as e:
                safe_log(f"❌ Error usando Playwright: {str(e)}")
            else:
                # Request inicial normal si no es sitio protegido
                try:
                    safe_log(f"🌐 Iniciando request a {url}")
                    start_time = time.time()
                    response = self.session.get(url, timeout=30, allow_redirects=True)
                    elapsed = time.time() - start_time
                    safe_log(f"⏱️ Tiempo de respuesta: {elapsed:.2f}s ({len(response.content)} bytes)")
                    safe_log(f"📡 Status Code: {response.status_code}")
                    safe_log(f"🔍 Headers: {dict(response.headers)}")
                    
                        # Log content preview if available
                    try:
                        safe_log(f"📄 Content preview: {response.text[:500]}...")
                    except Exception:
                        pass
                    # Actualizar delay adaptativo
                    domain = urlparse(url).netloc   
                    self.adjust_delay(elapsed, domain)

                    # Verificar respuesta
                    if not response:
                        raise Exception("Error: No se recibió respuesta")
                    if response.status_code >= 400:
                        error_msg = f"Error {response.status_code}"
                        if response.reason:
                            error_msg += f" - {response.reason}"
                        if 'cf-mitigated' in response.headers:
                            error_msg += " (Cloudflare Challenge detectado)"
                        raise Exception(error_msg)

                except Exception as e:
                    safe_log(f"⚠️ Error en request inicial: {str(e)}")
                    raise

            # Si llegamos aquí es porque o bien falló el request normal o se necesita renderizado JavaScript
            # Continuamos con Playwright
            if needs_js or getattr(self, 'force_playwright', False):
                if getattr(self, 'force_playwright', False):
                    safe_log(f"⚙️ Forzando render con Playwright para: {url}")
                else:
                    safe_log(f"⚙️ Contenido dinámico detectado en {url} — intentando render con Playwright...")
                try:
                    from playwright.sync_api import sync_playwright
                    try:
                        with sync_playwright() as p:
                            browser = None
                            context = None
                            page = None
                            try:
                                browser = p.chromium.launch(
                                    headless=getattr(self, 'headless_mode', True)
                                )
                                # Crear contexto con headers similares a requests y opciones más tolerantes
                                extra_headers = {
                                    'User-Agent': self.session.headers.get('User-Agent', ''),
                                    'Accept-Language': self.session.headers.get('Accept-Language', 'en-US')
                                }
                                context = browser.new_context(
                                    user_agent=self.session.headers.get('User-Agent'),
                                    viewport={'width': 1280, 'height': 800},
                                    bypass_csp=True,
                                    ignore_https_errors=True,
                                    extra_http_headers=extra_headers
                                )
                                page = context.new_page()
                                page.set_default_navigation_timeout(35000)

                                # Registrar logs del navegador para diagnóstico
                                try:
                                    page.on('console', lambda msg: safe_log(f"playwright.console[{msg.type}]: {msg.text}"))
                                except Exception:
                                    pass
                                try:
                                    page.on('pageerror', lambda exc: safe_log(f"playwright.pageerror: {exc}"))
                                except Exception:
                                    pass

                                # Intentar navegación con varios wait states y un pequeño retry
                                navigated = False
                                try:
                                    page.goto(url, wait_until='networkidle')
                                    navigated = True
                                except Exception:
                                    try:
                                        page.goto(url, wait_until='load')
                                        navigated = True
                                    except Exception:
                                        navigated = False

                                # Si navegó, esperar a que aparezca contenido relevante (h1 o title)
                                rendered = ''
                                if navigated:
                                    try:
                                        # Esperar selector que indique contenido cargado
                                        page.wait_for_selector('h1, title', timeout=7000)
                                    except Exception:
                                        # Si no aparece, esperar un poco más
                                        try:
                                            page.wait_for_timeout(1500)
                                        except Exception:
                                            pass

                                    # Espera adicional para Cloudflare u otros desafíos
                                    post_load_wait = getattr(self, 'post_load_wait', 0)
                                    if post_load_wait > 0:
                                        safe_log(f"⏳ Esperando {post_load_wait}s adicionales para desafíos de seguridad...")
                                        try:
                                            page.wait_for_timeout(post_load_wait * 1000)
                                            safe_log("✅ Espera completada")
                                        except Exception as e:
                                            safe_log(f"⚠️ Error en espera adicional: {e}")

                                    try:
                                        rendered = page.content()
                                    except Exception:
                                        rendered = ''

                                # Cerrar contexto/browser de forma segura
                                try:
                                    if context:
                                        context.close()
                                except Exception:
                                    pass
                                try:
                                    if browser:
                                        browser.close()
                                except Exception:
                                    pass

                                if rendered:
                                    # Re-parsing y re-extracción de datos a partir del HTML renderizado
                                    soup = BeautifulSoup(rendered, 'html.parser')
                                    # Crear un objeto response-like mínimo con status_code=200 para compatibilidad
                                    class _FakeResp:
                                        status_code = 200
                                        headers = {}
                                    try:
                                        page_data = self.extract_seo_data(url, soup, _FakeResp(), progress_callback, progress_data)
                                        used_playwright = True
                                        safe_log(f"✅ Renderizado con Playwright completado para: {url}")
                                    except Exception as e:
                                        safe_log(f"⚠️ Error extrayendo datos después del render: {e}")
                                else:
                                    safe_log(f"⚠️ Playwright no devolvió HTML renderizado para: {url}")

                            except Exception as e:
                                # Errores durante la navegación con Playwright
                                safe_log(f"⚠️ Error durante navegación Playwright: {e}")
                                try:
                                    if context:
                                        context.close()
                                except Exception:
                                    pass
                                try:
                                    if browser:
                                        browser.close()
                                except Exception:
                                    pass
                    except Exception as e:
                        safe_log(f"⚠️ Error launching/using Playwright: {e}")
                except ImportError:
                    safe_log("⚠️ Playwright no está instalado. Instala 'playwright' en el entorno y ejecuta 'playwright install' para instalar los navegadores.")
                except Exception as e:
                    # Errores al iniciar Playwright (ej. navegadores no instalados)
                    safe_log(f"⚠️ No se pudo iniciar Playwright: {e}. Si Playwright está instalado, ejecuta 'playwright install' en tu terminal.")
            
            # Procesar imágenes si está habilitado
            if self.analyze_images:
                seen_imgs = set()
                for img in soup.find_all('img'):
                    # Obtener URL de la imagen
                    img_src = None
                    for attr in ['src', 'data-src', 'data-srcset', 'srcset']:
                        val = img.get(attr, '').strip()
                        if val:
                            if attr in ['srcset', 'data-srcset']:
                                try:
                                    val = val.split(',')[0].strip().split(' ')[0]
                                except Exception:
                                    continue
                            img_src = val
                            break

                    # Buscar en background-image si no hay src
                    if not img_src:
                        style = img.get('style', '')
                        if 'background-image' in style.lower():
                            try:
                                match = re.search(r'url\([\'"]?(.*?)[\'"]?\)', style)
                                if match:
                                    img_src = match.group(1)
                            except Exception:
                                pass

                    if not img_src:
                        continue

                    # Convertir a URL absoluta
                    try:
                        img_url = urljoin(url, img_src)
                        if not any(img_url.startswith(proto) for proto in ['http://', 'https://', 'data:']):
                            continue
                    except Exception:
                        continue
                    
                    # Evitar duplicados en la misma página
                    if img_url in seen_imgs:
                        continue
                    seen_imgs.add(img_url)
                    
                    # Verificar si la imagen es parte del header/footer
                    if img_url in self.header_footer_images:
                        continue
                        
                    # Actualizar frecuencia de la imagen
                    self.image_frequency[img_url] = self.image_frequency.get(img_url, 0) + 1
                    
                    # Si la imagen aparece en más del 80% de las páginas analizadas,
                    # considerarla como parte del header/footer
                    if len(self.visited) > 5 and self.image_frequency[img_url] > len(self.visited) * 0.8:
                        self.header_footer_images.add(img_url)
                        continue
                    
                    # Atributos de la imagen
                    alt_text = img.get('alt', '')
                    img_title = img.get('title', '')
                    
                    # Determinar tipo de imagen
                    img_type = ''
                    # Por extensión
                    if '.' in img_url and not img_url.startswith('data:'):
                        img_ext = os.path.splitext(img_url.split('?')[0].lower())[1].lstrip('.')
                        if img_ext in ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'ico', 'bmp']:
                            img_type = img_ext.upper()
                    
                    # Por atributos type
                    if not img_type:
                        for attr in ['type', 'data-type']:
                            type_val = img.get(attr, '').lower()
                            if type_val and 'image/' in type_val:
                                img_type = type_val.split('/')[-1].upper()
                                break

                    # Para URLs data:
                    if not img_type and img_url.startswith('data:'):
                        try:
                            mime_type = img_url.split(';')[0].split(':')[1].lower()
                            if 'image/' in mime_type:
                                img_type = mime_type.split('/')[-1].upper()
                        except Exception:
                            pass

                    # Verificar tipo por HEAD request
                    if not img_type and not img_url.startswith('data:'):
                        try:
                            self.session.headers.update({'User-Agent': random.choice(self.user_agents)})
                            resp = self.session.head(img_url, timeout=5, allow_redirects=True)
                            content_type = resp.headers.get('content-type', '').lower()
                            if 'image/' in content_type:
                                img_type = content_type.split('/')[-1].upper()
                        except Exception:
                            pass

                    if not img_type:
                        img_type = 'Desconocido'

                    # Obtener peso de la imagen
                    img_size = 0
                    img_status = "No funcional"
                    try:
                        if not img_url.startswith('data:'):
                            img_response = self.session.head(img_url, timeout=5, allow_redirects=True)
                            if img_response.status_code == 200:
                                img_size = int(img_response.headers.get('content-length', 0))
                                img_status = "Funcional"
                                
                                if img_size == 0:
                                    img_response = self.session.get(img_url, timeout=5, stream=True)
                                    if img_response.status_code == 200:
                                        img_size = int(img_response.headers.get('content-length', 0))
                                        img_status = "Funcional"
                    except Exception:
                        pass

                    # Formato de tamaño
                    if img_size > 0:
                        if img_size >= 1024 * 1024:
                            img_size_str = f"{img_size / (1024 * 1024):.2f} MB"
                        elif img_size >= 1024:
                            img_size_str = f"{img_size / 1024:.2f} KB"
                        else:
                            img_size_str = f"{img_size} B"
                    else:
                        img_size_str = "Desconocido"

                    self.image_records.append({
                        'Página Origen': url,
                        'URL Imagen': img_url,
                        '¿Tiene Title?': bool(img_title),
                        'Title': img_title,
                        '¿Tiene ALT?': bool(alt_text),
                        'ALT': alt_text,
                        'Tipo Imagen': img_type,
                        'Peso': img_size_str,
                        'Estado': img_status
                    })
           
            # Analizar enlaces si está habilitado
            if self.analyze_links:
                links = soup.find_all('a', href=True)
                _ = self.check_broken_links(url, links)

                # Procesar enlaces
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

                    # Obtener el dominio base y el dominio del enlace
                    base_domain = urlparse(self.base_url).netloc.lower().replace('www.', '')
                    link_domain = urlparse(full_url).netloc.lower().replace('www.', '')
                    is_internal = link_domain == base_domain

                    # Verificar estado del enlace
                    status_code = None
                    is_broken = False
                    try:
                        self.session.headers.update({'User-Agent': random.choice(self.user_agents)})
                        resp = self.session.head(full_url, timeout=5, allow_redirects=True)
                        status_code = resp.status_code

                        if status_code is None or status_code >= 400:
                            try:
                                resp_get = self.session.get(full_url, timeout=7, allow_redirects=True, stream=True)
                                _ = next(resp_get.iter_content(chunk_size=64), b'')
                                status_code = resp_get.status_code
                            except Exception:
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

                    # Registro detallado del enlace
                    self.link_records.append({
                        'Source Page': url,
                        'Source Domain': urlparse(url).netloc,
                        'Target URL': full_url,
                        'Target Domain': urlparse(full_url).netloc,
                        'Tipo': 'Interno' if is_internal else 'Externo',
                        'Status Code': status_code,
                        'Roto': is_broken
                    })

                    # Encolar enlaces internos
                    # Verificar si es interno usando la nueva función de comparación de dominios
                    is_internal = self.is_same_domain(full_url, self.base_url)
                    
                    # Procesar enlaces internos sin límite cuando max_pages=1
                    if (is_internal and not self.specific_urls and
                        self.is_valid_url(full_url) and 
                        full_url not in self.visited and 
                        full_url not in self.to_visit and
                        self.is_running):
                        # Si max_pages=1 ignoramos el límite, si no verificamos el límite
                        if self.max_pages == 1 or len(self.visited) + len(self.to_visit) < self.max_pages:
                            self.to_visit.append(full_url)
            else:
                # Si no se analizan enlaces, solo recolectar los enlaces internos para navegación
                if not self.specific_urls:
                    links = soup.find_all('a', href=True)
                    for link in links:
                        href = link.get('href', '').strip()
                        if not href:
                            continue
                        full_url = urljoin(url, href)
                        is_internal = self.base_url in full_url
                        # No aplicar límite de páginas si max_pages=1
                        if (is_internal and 
                            self.is_valid_url(full_url) and 
                            full_url not in self.visited and 
                            full_url not in self.to_visit and
                            self.is_running):
                            # Solo verificar límite si max_pages != 1
                            if self.max_pages == 1 or len(self.visited) + len(self.to_visit) < self.max_pages:
                                self.to_visit.append(full_url)
                                if len(self.to_visit) % 100 == 0 and progress_callback:
                                    progress_callback(f"📑 Cola de URLs pendientes: {len(self.to_visit)}", progress_data)
            
            self.results.append(page_data)
            
            # Actualizar progreso
            if progress_callback:
                progress_data['completed'] = len(self.visited)
                elapsed_time = time.time() - progress_data['start_time']
                
                if progress_data['completed'] > 0:
                    avg_time_per_page = elapsed_time / progress_data['completed']
                    
                    if self.max_pages == 1 and not self.specific_urls:
                        # Formatear tiempo transcurrido
                        elapsed_mins = int(elapsed_time // 60)
                        elapsed_secs = int(elapsed_time % 60)
                        elapsed_str = f"{elapsed_mins} minuto{'s' if elapsed_mins != 1 else ''}, {elapsed_secs} segundo{'s' if elapsed_secs != 1 else ''}" if elapsed_mins > 0 else f"{elapsed_secs} segundo{'s' if elapsed_secs != 1 else ''}"
                        
                        progress_callback(
                            f"✅ Completado: {url}\n"
                            f"   📊 Progreso: {progress_data['completed']} páginas analizadas\n"
                            f"   ⏱️ Tiempo transcurrido: {elapsed_str}\n"
                            f"   📝 Word count: {page_data['Word Count']}\n"
                            f"   🔄 URLs pendientes: {len(self.to_visit)}",
                            progress_data
                        )
                    else:
                        remaining_pages = progress_data['total'] - progress_data['completed']
                        estimated_time_remaining = avg_time_per_page * remaining_pages
                        
                        # Formatear tiempo transcurrido
                        elapsed_mins = int(elapsed_time // 60)
                        elapsed_secs = int(elapsed_time % 60)
                        elapsed_str = f"{elapsed_mins} minuto{'s' if elapsed_mins != 1 else ''}, {elapsed_secs} segundo{'s' if elapsed_secs != 1 else ''}" if elapsed_mins > 0 else f"{elapsed_secs} segundo{'s' if elapsed_secs != 1 else ''}"
                        
                        # Formatear tiempo restante
                        remaining_hours = int(estimated_time_remaining // 3600)
                        remaining_mins = int((estimated_time_remaining % 3600) // 60)
                        remaining_secs = int(estimated_time_remaining % 60)
                        
                        remaining_str = []
                        if remaining_hours > 0:
                            remaining_str.append(f"{remaining_hours} hora{'s' if remaining_hours != 1 else ''}")
                        if remaining_mins > 0:
                            remaining_str.append(f"{remaining_mins} minuto{'s' if remaining_mins != 1 else ''}")
                        if remaining_secs > 0 or not remaining_str:  # Incluir segundos si no hay otros valores
                            remaining_str.append(f"{remaining_secs} segundo{'s' if remaining_secs != 1 else ''}")
                        
                        remaining_time_str = ", ".join(remaining_str)
                        
                        progress_callback(
                            f"✅ Completado: {url}\n"
                            f"   📊 Progreso: {progress_data['completed']}/{progress_data['total']} "
                            f"({progress_data['completed']/progress_data['total']*100:.1f}%)\n"
                            f"   ⏱️ Tiempo transcurrido: {elapsed_str}\n"
                            f"   ⏳ Tiempo estimado restante: {remaining_time_str}\n"
                            f"   📝 Word count: {page_data['Word Count']}",
                            progress_data
                        )
                else:
                    progress_callback(f"✅ Completado: {url}", progress_data)
            
            # Aplicar delay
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
            tb = traceback.format_exc()
            error_msg = f"❌ Error analizando {url}: {str(e)}\n{tb}"
            if progress_callback:
                progress_callback(error_msg, progress_data)
            self.results.append({
                'URL': url,
                'Error': str(e),
                'Traceback': tb,
                'Status Code': 'Error'
            })
            
    def crawl_site(self, progress_callback=None, completion_callback=None):
        """Ejecuta el análisis completo del sitio."""
        progress_data = {
            'start_time': time.time(),
            'total': len(self.to_visit) if self.specific_urls else (self.max_pages if self.max_pages != 1 else float('inf')),
            'completed': 0
        }
        
        if self.max_pages == 1 and not self.specific_urls:
            if progress_callback:
                progress_callback("ℹ️ Máx. páginas = 1 (sin límite). El crawler recorrerá todo el dominio hasta agotarse.", progress_data)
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
        
        while self.to_visit and self.is_running:
            # Solo verificar límite si max_pages != 1
            if self.max_pages != 1 and len(self.visited) >= self.max_pages:
                if progress_callback:
                    progress_callback(f"🎯 Alcanzado límite de {self.max_pages} páginas", progress_data)
                break
            
            if not self.to_visit:
                if progress_callback:
                    progress_callback("🏁 No hay más URLs por visitar", progress_data)
                break

            url = self.to_visit.popleft()
            
            if url not in self.visited:
                self.visited.add(url)
                progress_data['completed'] = len(self.visited)
                self.crawl_page(url, progress_callback, progress_data)
        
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
            
    def _get_image_type(self, img_url):
        """Determina el tipo de imagen basado en la URL o contenido."""
        # Por extensión
        if '.' in img_url and not img_url.startswith('data:'):
            img_ext = os.path.splitext(img_url.split('?')[0].lower())[1].lstrip('.')
            if img_ext in ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'ico', 'bmp']:
                return img_ext.upper()
        
        # Para URLs data:
        if img_url.startswith('data:'):
            try:
                mime_type = img_url.split(';')[0].split(':')[1].lower()
                if 'image/' in mime_type:
                    return mime_type.split('/')[-1].upper()
            except Exception:
                pass

        return 'Desconocido'

    def generate_report(self, progress_callback=None):
        """Genera un reporte Excel con los resultados del análisis."""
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
                
                # Calcular agregados
                try:
                    img_df_all = pd.DataFrame(self.image_records) if self.image_records else pd.DataFrame()
                except Exception:
                    img_df_all = pd.DataFrame()

                try:
                    links_df_all = pd.DataFrame(self.link_records) if self.link_records else pd.DataFrame()
                except Exception:
                    links_df_all = pd.DataFrame()

                # Promedios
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
                
                # Lista de problemas
                issues = []
                
                # Mapas de duplicados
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
                
                # Problemas por duplicados (Meta Titulo)
                for title, urls in title_map.items():
                    if len(urls) > 1:
                        for u in urls:
                            issues.append({'URL': u, 'Problema': f'Meta Título duplicado ({len(urls)} páginas)', 'Tipo': 'Meta Título', 'Gravedad': 'Media'})
                
                # Problemas por duplicados (H1)
                for h1_text, urls in h1_map.items():
                    if len(urls) > 1:
                        for u in urls:
                            issues.append({'URL': u, 'Problema': f'H1 duplicado ({len(urls)} páginas)', 'Tipo': 'Encabezado H1', 'Gravedad': 'Media'})
                
                # Validaciones individuales
                images_without_alt = {}
                try:
                    if hasattr(self, 'image_records') and self.image_records:
                        img_df_counts = pd.DataFrame(self.image_records)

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

                        # Meta Titulo
                        title_len = result.get('Longitud Meta Titulo', 0)
                        if title_len > 60:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Título muy largo ({title_len} chars)', 'Tipo': 'Meta Título', 'Gravedad': 'Media'})
                        elif 0 < title_len < 10:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Título muy corto ({title_len} chars)', 'Tipo': 'Meta Título', 'Gravedad': 'Alta'})
                        elif title_len == 0:
                            issues.append({'URL': result['URL'], 'Problema': 'Sin Meta Título', 'Tipo': 'Meta Título', 'Gravedad': 'Alta'})

                        # Meta Description
                        desc_len = result.get('Longitud Meta Description', 0)
                        if desc_len > 160:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Description muy larga ({desc_len} chars)', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})
                        elif desc_len < 50 and desc_len > 0:
                            issues.append({'URL': result['URL'], 'Problema': f'Meta Description muy corta ({desc_len} chars)', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})
                        elif desc_len == 0:
                            issues.append({'URL': result['URL'], 'Problema': 'Sin Meta Description', 'Tipo': 'Meta Description', 'Gravedad': 'Media'})

                        # Imágenes sin alt
                        imgs_sin_alt = images_without_alt.get(result.get('URL'), 0)
                        if imgs_sin_alt and imgs_sin_alt > 0:
                            issues.append({'URL': result['URL'], 'Problema': f"{imgs_sin_alt} imágenes sin alt", 'Tipo': 'Imágenes', 'Gravedad': 'Media'})

                        # URL muy larga
                        if result.get('longitud_url', 0) > 115:
                            issues.append({'URL': result['URL'], 'Problema': f'URL muy larga ({result["longitud_url"]} chars)', 'Tipo': 'URL', 'Gravedad': 'Media'})
                
                if issues:
                    pd.DataFrame(issues).to_excel(writer, sheet_name='Problemas SEO', index=False)
                
                # Redirecciones
                if self.redirected_urls:
                    redirect_df = pd.DataFrame(self.redirected_urls)
                    redirect_df.to_excel(writer, sheet_name='Redirecciones', index=False)

                # Imágenes sin duplicados
                if hasattr(self, 'image_records') and self.image_records:
                    try:
                        img_df = pd.DataFrame(self.image_records)
                        img_df = img_df.drop_duplicates(subset=['Página Origen', 'URL Imagen'])
                        img_df.to_excel(writer, sheet_name='Imágenes', index=False)
                    except Exception:
                        pass

                # Enlaces detallados
                try:
                    if hasattr(self, 'link_records') and self.link_records:
                        links_df = pd.DataFrame(self.link_records)
                        cols = ['Source Page', 'Source Domain', 'Target URL', 'Target Domain', 'Tipo', 'Status Code', 'Roto']
                        cols_present = [c for c in cols if c in links_df.columns]
                        links_df = links_df[cols_present]
                        links_df.to_excel(writer, sheet_name='Enlaces Detallados', index=False)
                except Exception:
                    pass

            if progress_callback:
                progress_callback(f"💾 Reporte guardado como: {filename}")
            
            return filename
            
        except Exception as e:
            if progress_callback:
                progress_callback(f"❌ Error al guardar el reporte: {str(e)}")
            return None