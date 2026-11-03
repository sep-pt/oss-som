import os
from pathlib import Path
import uuid
import subprocess
import re
from datetime import datetime, timezone

from rdflib import Graph, Namespace, RDF, RDFS, Literal, XSD

from github import Github, Auth

from pydriller import Git

from dateutil.relativedelta import relativedelta

from mi_java import calculate_mi
from github_retention import calculate_retention


UUID5_OSS_SOM_NAMESPACE = uuid.UUID("643fff4e-5f2c-48b0-8e49-e2220eb87145")

file_path = Path("./model/oss-som.ttl")

# Создаем пустой граф
g = Graph()

# Проверяем, существует ли файл
if file_path.exists():
    print(f"Загрузка локальной онтологии из файла: {file_path.resolve()}...")
    g.parse(file_path, format="turtle")
else:
    print(f"Ошибка: Файл {file_path} не найден!")
    exit()

# находим namespace
detected_uri = None
for prefix, namespace_uri in g.namespaces():
    if prefix == "":
        detected_uri = namespace_uri
        break

print(f"Найдена namespace: {namespace_uri}")
OSS_SOM = Namespace(namespace_uri)

token = os.getenv("GITHUB_API_TOKEN")

gh = Github(auth=Auth.Token(token))
gh_repo = gh.get_repo("google/gson")
print(f"{gh_repo.full_name}: {gh_repo.stargazers_count} звёзд")
print(f"Repo URL: {gh_repo.clone_url}")

# клонируем репозиторий
local_repo_path = "repos/" + gh_repo.name 
# subprocess.run(["git", "clone", "--progress", gh_repo.clone_url, local_repo_path])

# загружаем данные в pydryller
local_repo = Git(local_repo_path)

# выбираем все теги и сортируем их по дате для поиска первой версии
VERSION_RE = re.compile(r'\d+(?:\.\d+)+')
sorted_tags = sorted(local_repo.repo.tags, key=lambda t: t.commit.committed_date)
snapshot_date = None
for tag in sorted_tags:
    if VERSION_RE.search(tag.name):
        snapshot_date = tag.commit.committed_datetime
        break

print(f"Первая версия была выпущена: {snapshot_date:%Y-%m-%d}")

snapshots = []
while snapshot_date < datetime.now(timezone.utc):
    snapshots.append(snapshot_date)
    snapshot_date += relativedelta(months=6)

print(len(snapshots))

# создаем новый репозиторий на основании данных из GitHub
gh_repo_uri = OSS_SOM.term(str(uuid.uuid5(UUID5_OSS_SOM_NAMESPACE, gh_repo.full_name)))
g.add((gh_repo_uri, RDF.type, OSS_SOM.SoftwareProduct))
g.add((gh_repo_uri, RDFS.label, Literal(gh_repo.full_name)))
g.add((gh_repo_uri, OSS_SOM.hasRepositoryURL, Literal(gh_repo.clone_url, datatype=XSD.anyURI)))

gh.close()


# считаем индекс сопровождаемости
mi = calculate_mi(Path(local_repo_path + "/gson/src/main/java"))
print(f"mi: {mi}")

# считаем retention
retention = calculate_retention("google/gson", "2026-02", "2026-08", exclude_bots=True)
for row in retention:
    print(
        f"{row['month']}: active={row['active_users']}, "
        f"retention={row['retention_pct']}%"
    )



# Создаем новый репозиторий (экземпляр класса SoftwareProduct)
repo1_uri = OSS_SOM.Repo1
g.add((repo1_uri, RDF.type, OSS_SOM.SoftwareProduct))
g.add((repo1_uri, RDFS.label, Literal("Repo1")))

# Проверяем, что данные добавлены
print("\nДобавленные данные для Repo1:")
nm = g.namespace_manager
for s, p, o in g.triples((repo1_uri, None, None)):
    print(f"  {s.n3(nm)} -> {p.n3(nm)} -> {o.n3(nm)}")

print("\nДобавленные данные для GitHub Repo:")
for s, p, o in g.triples((gh_repo_uri, None, None)):
    print(f"  {s.n3(nm)} -> {p.n3(nm)} -> {o.n3(nm)}")
