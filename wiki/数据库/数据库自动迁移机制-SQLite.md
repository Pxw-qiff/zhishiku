# 数据库自动迁移机制

**摘要**：应用程序在持续迭代过程中，数据库结构需要根据新功能需求不断演进，但手动管理数据库变更存在诸多问题：
**标签**：#数据库 #SQLite #自动迁移 #Schema管理 #向后兼容
**创建日期**：2026-04-09
**来源**：项目 Flickr图片下载器

---

## 业务背景

应用程序在持续迭代过程中，数据库结构需要根据新功能需求不断演进，但手动管理数据库变更存在诸多问题：

- **版本不一致**：不同环境下数据库结构版本不同步
- **升级风险**：手动执行SQL容易出错，缺乏回滚机制
- **配置缺失**：新增配置项在老版本数据库中缺失
- **开发效率**：每次部署需要手动检查和执行数据库变更

业务约束条件：
- 轻量级方案（适用于SQLite等嵌入式数据库）
- 向后兼容（老版本数据能平滑升级到新版本）
- 自动化执行（应用启动时自动检测和迁移）
- 安全可靠（迁移失败能够回滚，不破坏原有数据）

## 业务规则与数据设计

### 预期结构定义

**标准表结构**：定义应用程序期望的完整表结构
```python
EXPECTED_COLUMNS = {
    'tasks': {
        'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
        'task_type': 'TEXT NOT NULL',
        'source_url': 'TEXT NOT NULL',
        'source_id': 'TEXT',
        'keyword': 'TEXT',
        'save_path': 'TEXT NOT NULL',
        'resolution': 'TEXT DEFAULT "720p"',
        'proxy_enabled': 'BOOLEAN DEFAULT 0',
        'status': 'TEXT DEFAULT "pending"',
        'total_count': 'INTEGER DEFAULT 0',
        'downloaded_count': 'INTEGER DEFAULT 0',
        'failed_count': 'INTEGER DEFAULT 0',
        'skipped_count': 'INTEGER DEFAULT 0',
        'current_page': 'INTEGER DEFAULT 1',
        'created_at': 'DATETIME DEFAULT CURRENT_TIMESTAMP',
        'updated_at': 'DATETIME DEFAULT CURRENT_TIMESTAMP'
    },
    'images': {
        'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
        'task_id': 'INTEGER NOT NULL',
        'image_id': 'TEXT NOT NULL',
        'title': 'TEXT',
        'url_original': 'TEXT',
        'url_720p': 'TEXT',
        'url_1080p': 'TEXT',
        'url_4k': 'TEXT',
        'selected_url': 'TEXT',
        'file_path': 'TEXT',
        'file_size': 'INTEGER',
        'status': 'TEXT DEFAULT "pending"',
        'retry_count': 'INTEGER DEFAULT 0',
        'error_message': 'TEXT',
        'created_at': 'DATETIME DEFAULT CURRENT_TIMESTAMP',
        'updated_at': 'DATETIME DEFAULT CURRENT_TIMESTAMP'
    },
    'settings': {
        'key': 'TEXT PRIMARY KEY',
        'value': 'TEXT'
    },
    'logs': {
        'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
        'level': 'TEXT NOT NULL',
        'message': 'TEXT NOT NULL',
        'created_at': 'DATETIME DEFAULT CURRENT_TIMESTAMP'
    }
}
```

### 默认配置定义

**系统配置项**：确保必要的配置项存在
```python
DEFAULT_SETTINGS = {
    'api_key': '',
    'viewer_nsid': '',
    'csrf_token': '',
    'proxy_enabled': 'false',
    'proxy_url': '',
    'max_concurrent_downloads': '20',
    'download_timeout': '30',
    'retry_max_attempts': '3',
    'retry_delay': '2',
    'clash_enabled': 'false',
    'clash_url': 'http://127.0.0.1:9090',
    'clash_rotation_enabled': 'false',
    'clash_rotation_interval': '300'
}
```

### 迁移版本管理

**版本跟踪表**：记录每次迁移的执行情况
```sql
CREATE TABLE IF NOT EXISTS migration_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version TEXT NOT NULL,
    description TEXT,
    executed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    success BOOLEAN DEFAULT 1
);
```

## 完整实现流程

### 1. 启动时自动检测

```
应用程序启动
↓
连接数据库
↓
检查migration_history表是否存在
├── 不存在 → 初始化迁移系统
└── 存在 → 读取当前版本
↓
对比预期结构与实际结构
↓
生成迁移计划
↓
执行迁移操作
```

### 2. 结构差异检测

```
读取数据库现有表结构
↓
与EXPECTED_COLUMNS逐一对比
├── 表缺失 → 创建整个表
├── 字段缺失 → 添加字段
└── 字段类型不匹配 → 记录警告
↓
检查settings表配置完整性
↓
生成详细的迁移报告
```

### 3. 安全迁移执行

```
开始事务
↓
创建迁移锁文件
↓
逐项执行迁移操作
├── 成功 → 记录到migration_history
└── 失败 → 回滚事务，记录错误
↓
提交事务
↓
删除迁移锁文件
```

## 关键代码实现

### 数据库迁移管理器

```python
import sqlite3
import json
import fcntl
import os
import logging
from typing import Dict, List, Tuple, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class DatabaseMigrator:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.expected_columns = EXPECTED_COLUMNS
        self.default_settings = DEFAULT_SETTINGS
        
    def migrate_database(self):
        """执行数据库自动迁移"""
        migration_lock_file = f"{self.db_path}.migration.lock"
        
        # 获取迁移锁，防止并发迁移
        try:
            with open(migration_lock_file, 'w') as lock_file:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                
                logger.info("开始数据库自动迁移")
                
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute('PRAGMA foreign_keys = ON')
                    cursor = conn.cursor()
                    
                    # 初始化迁移版本管理
                    version_manager = MigrationVersionManager(cursor)
                    current_version = version_manager.get_current_version()
                    
                    # 执行结构化迁移
                    migration = StructuredMigration(cursor)
                    migration_result = migration.execute_migration(
                        self.expected_columns, 
                        self.default_settings
                    )
                    
                    # 记录迁移结果
                    if migration_result['success']:
                        new_version = f"auto_v{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                        version_manager.record_migration(
                            new_version,
                            f"自动迁移: {migration_result['summary']}",
                            True
                        )
                        logger.info(f"数据库迁移完成: {migration_result['summary']}")
                    else:
                        logger.error(f"数据库迁移失败: {migration_result['error']}")
                        raise Exception(f"Migration failed: {migration_result['error']}")
                    
                    conn.commit()
                    
        except IOError:
            logger.warning("另一个进程正在执行数据库迁移，跳过")
        except Exception as e:
            logger.error(f"数据库迁移异常: {e}")
            raise e
        finally:
            # 清理锁文件
            try:
                os.remove(migration_lock_file)
            except FileNotFoundError:
                pass
```

### 迁移版本管理器

```python
class MigrationVersionManager:
    def __init__(self, cursor: sqlite3.Cursor):
        self.cursor = cursor
        self._ensure_migration_table()
    
    def _ensure_migration_table(self):
        """确保迁移历史表存在"""
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS migration_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version TEXT NOT NULL,
                description TEXT,
                executed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                success BOOLEAN DEFAULT 1
            )
        ''')
    
    def get_current_version(self) -> Optional[str]:
        """获取当前数据库版本"""
        try:
            self.cursor.execute('''
                SELECT version FROM migration_history 
                WHERE success = 1 
                ORDER BY executed_at DESC 
                LIMIT 1
            ''')
            row = self.cursor.fetchone()
            return row[0] if row else None
        except sqlite3.Error as e:
            logger.warning(f"获取当前版本失败: {e}")
            return None
    
    def record_migration(self, version: str, description: str, success: bool):
        """记录迁移执行结果"""
        self.cursor.execute('''
            INSERT INTO migration_history (version, description, success)
            VALUES (?, ?, ?)
        ''', (version, description, success))
        
        logger.info(f"迁移记录已保存: {version} - {description} ({'成功' if success else '失败'})")
    
    def get_migration_history(self, limit: int = 10) -> List[Dict]:
        """获取迁移历史记录"""
        self.cursor.execute('''
            SELECT version, description, executed_at, success
            FROM migration_history
            ORDER BY executed_at DESC
            LIMIT ?
        ''', (limit,))
        
        results = []
        for row in self.cursor.fetchall():
            results.append({
                'version': row[0],
                'description': row[1],
                'executed_at': row[2],
                'success': bool(row[3])
            })
        
        return results
```

### 结构化迁移执行器

```python
class StructuredMigration:
    def __init__(self, cursor: sqlite3.Cursor):
        self.cursor = cursor
    
    def execute_migration(self, expected_columns: Dict, default_settings: Dict) -> Dict:
        """执行结构化迁移"""
        result = {
            'success': False,
            'summary': '',
            'details': [],
            'error': None
        }
        
        try:
            # 1. 检查和创建缺失的表
            table_results = self._ensure_tables(expected_columns)
            result['details'].extend(table_results)
            
            # 2. 检查和添加缺失的列
            column_results = self._ensure_columns(expected_columns)
            result['details'].extend(column_results)
            
            # 3. 检查和添加缺失的配置
            setting_results = self._ensure_settings(default_settings)
            result['details'].extend(setting_results)
            
            # 生成迁移摘要
            result['summary'] = self._generate_summary(result['details'])
            result['success'] = True
            
        except Exception as e:
            result['error'] = str(e)
            logger.error(f"结构化迁移失败: {e}")
        
        return result
    
    def _ensure_tables(self, expected_columns: Dict) -> List[Dict]:
        """确保所有必要的表存在"""
        results = []
        
        # 获取现有表列表
        self.cursor.execute('''
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name NOT LIKE 'sqlite_%'
        ''')
        existing_tables = {row[0] for row in self.cursor.fetchall()}
        
        for table_name, columns in expected_columns.items():
            if table_name not in existing_tables:
                # 创建缺失的表
                columns_sql = ', '.join([f"{col} {definition}" for col, definition in columns.items()])
                create_sql = f"CREATE TABLE {table_name} ({columns_sql})"
                
                self.cursor.execute(create_sql)
                results.append({
                    'type': 'table_created',
                    'table': table_name,
                    'description': f'创建表 {table_name}'
                })
                logger.info(f"创建表: {table_name}")
        
        return results
    
    def _ensure_columns(self, expected_columns: Dict) -> List[Dict]:
        """确保所有必要的列存在"""
        results = []
        
        for table_name, expected_cols in expected_columns.items():
            # 获取表的现有列信息
            self.cursor.execute(f"PRAGMA table_info({table_name})")
            existing_columns = {row[1]: row[2] for row in self.cursor.fetchall()}  # {column_name: type}
            
            for col_name, col_definition in expected_cols.items():
                if col_name not in existing_columns:
                    # 添加缺失的列
                    try:
                        alter_sql = f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_definition}"
                        self.cursor.execute(alter_sql)
                        results.append({
                            'type': 'column_added',
                            'table': table_name,
                            'column': col_name,
                            'description': f'在表 {table_name} 中添加列 {col_name}'
                        })
                        logger.info(f"添加列: {table_name}.{col_name}")
                    except sqlite3.Error as e:
                        logger.warning(f"添加列失败: {table_name}.{col_name}, 错误: {e}")
                        results.append({
                            'type': 'column_add_failed',
                            'table': table_name,
                            'column': col_name,
                            'error': str(e),
                            'description': f'添加列失败: {table_name}.{col_name}'
                        })
        
        return results
    
    def _ensure_settings(self, default_settings: Dict) -> List[Dict]:
        """确保所有默认配置存在"""
        results = []
        
        # 获取现有配置
        self.cursor.execute('SELECT key FROM settings')
        existing_keys = {row[0] for row in self.cursor.fetchall()}
        
        missing_settings = []
        for key, default_value in default_settings.items():
            if key not in existing_keys:
                missing_settings.append((key, default_value))
        
        # 批量插入缺失的配置
        if missing_settings:
            self.cursor.executemany(
                'INSERT INTO settings (key, value) VALUES (?, ?)',
                missing_settings
            )
            
            for key, value in missing_settings:
                results.append({
                    'type': 'setting_added',
                    'key': key,
                    'value': value,
                    'description': f'添加配置项: {key} = {value}'
                })
                logger.info(f"添加配置: {key} = {value}")
        
        return results
    
    def _generate_summary(self, details: List[Dict]) -> str:
        """生成迁移操作摘要"""
        counts = {}
        for detail in details:
            detail_type = detail['type']
            counts[detail_type] = counts.get(detail_type, 0) + 1
        
        summary_parts = []
        if counts.get('table_created', 0) > 0:
            summary_parts.append(f"创建{counts['table_created']}个表")
        if counts.get('column_added', 0) > 0:
            summary_parts.append(f"添加{counts['column_added']}个字段")
        if counts.get('setting_added', 0) > 0:
            summary_parts.append(f"添加{counts['setting_added']}个配置项")
        
        return ', '.join(summary_parts) if summary_parts else '无需迁移'
```

### 迁移状态检查器

```python
class MigrationStatusChecker:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.expected_columns = EXPECTED_COLUMNS
        self.default_settings = DEFAULT_SETTINGS
    
    def check_database_status(self) -> Dict:
        """检查数据库当前状态"""
        status = {
            'database_exists': False,
            'tables_status': {},
            'settings_status': {},
            'migration_needed': False,
            'issues': []
        }
        
        if not os.path.exists(self.db_path):
            status['issues'].append('数据库文件不存在')
            status['migration_needed'] = True
            return status
        
        status['database_exists'] = True
        
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                
                # 检查表状态
                status['tables_status'] = self._check_tables_status(cursor)
                
                # 检查配置状态
                status['settings_status'] = self._check_settings_status(cursor)
                
                # 判断是否需要迁移
                for table_status in status['tables_status'].values():
                    if not table_status['exists'] or table_status['missing_columns']:
                        status['migration_needed'] = True
                        break
                
                if status['settings_status']['missing_settings']:
                    status['migration_needed'] = True
                
        except Exception as e:
            status['issues'].append(f'数据库检查异常: {e}')
            status['migration_needed'] = True
        
        return status
    
    def _check_tables_status(self, cursor: sqlite3.Cursor) -> Dict:
        """检查表结构状态"""
        tables_status = {}
        
        # 获取现有表
        cursor.execute('''
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name NOT LIKE 'sqlite_%'
        ''')
        existing_tables = {row[0] for row in cursor.fetchall()}
        
        for table_name, expected_cols in self.expected_columns.items():
            table_info = {
                'exists': table_name in existing_tables,
                'missing_columns': [],
                'existing_columns': []
            }
            
            if table_info['exists']:
                # 检查列完整性
                cursor.execute(f"PRAGMA table_info({table_name})")
                existing_columns = {row[1] for row in cursor.fetchall()}
                table_info['existing_columns'] = list(existing_columns)
                
                for col_name in expected_cols.keys():
                    if col_name not in existing_columns:
                        table_info['missing_columns'].append(col_name)
            
            tables_status[table_name] = table_info
        
        return tables_status
    
    def _check_settings_status(self, cursor: sqlite3.Cursor) -> Dict:
        """检查配置项状态"""
        settings_status = {
            'table_exists': False,
            'existing_settings': [],
            'missing_settings': []
        }
        
        try:
            cursor.execute('SELECT key, value FROM settings')
            existing_settings = dict(cursor.fetchall())
            settings_status['table_exists'] = True
            settings_status['existing_settings'] = list(existing_settings.keys())
            
            for key in self.default_settings.keys():
                if key not in existing_settings:
                    settings_status['missing_settings'].append(key)
                    
        except sqlite3.OperationalError:
            # settings表不存在
            settings_status['missing_settings'] = list(self.default_settings.keys())
        
        return settings_status
```

### 批量数据迁移处理器

```python
class BatchDataMigrator:
    def __init__(self, cursor: sqlite3.Cursor, batch_size: int = 1000):
        self.cursor = cursor
        self.batch_size = batch_size
    
    def migrate_large_table_data(self, table_name: str, migration_func, **kwargs) -> Dict:
        """批量处理大表数据迁移"""
        result = {
            'total_processed': 0,
            'batches_processed': 0,
            'errors': []
        }
        
        try:
            # 获取总记录数
            self.cursor.execute(f'SELECT COUNT(*) FROM {table_name}')
            total_records = self.cursor.fetchone()[0]
            
            if total_records == 0:
                return result
            
            logger.info(f'开始批量迁移表 {table_name}, 总记录数: {total_records}')
            
            offset = 0
            while offset < total_records:
                try:
                    # 分批获取数据
                    self.cursor.execute(
                        f'SELECT * FROM {table_name} LIMIT ? OFFSET ?',
                        (self.batch_size, offset)
                    )
                    batch_data = self.cursor.fetchall()
                    
                    if not batch_data:
                        break
                    
                    # 执行批次迁移函数
                    migration_func(batch_data, **kwargs)
                    
                    result['total_processed'] += len(batch_data)
                    result['batches_processed'] += 1
                    offset += self.batch_size
                    
                    # 记录进度
                    progress = (result['total_processed'] / total_records) * 100
                    logger.info(f'表 {table_name} 迁移进度: {progress:.1f}% ({result["total_processed"]}/{total_records})')
                    
                except Exception as e:
                    error_msg = f'批次 {result["batches_processed"] + 1} 迁移失败: {e}'
                    result['errors'].append(error_msg)
                    logger.error(error_msg)
                    # 可以选择继续处理下一批次或者终止
                    offset += self.batch_size  # 继续下一批次
            
            logger.info(f'表 {table_name} 数据迁移完成, 处理记录: {result["total_processed"]}')
            
        except Exception as e:
            error_msg = f'批量迁移表 {table_name} 异常: {e}'
            result['errors'].append(error_msg)
            logger.error(error_msg)
        
        return result
```

## 遇到的问题与解决过程

### 问题1：SQLite ALTER TABLE限制

**发现场景**：SQLite不支持删除列或修改列类型，导致某些结构变更无法自动执行。

**问题分析**：
- SQLite的ALTER TABLE只支持添加列
- 不支持删除列、重命名列、修改列类型
- 复杂变更需要重建整个表

**解决方案**：表重建策略
```python
def rebuild_table_with_new_structure(table_name: str, new_structure: Dict):
    """重建表以支持复杂结构变更"""
    temp_table = f"{table_name}_temp"
    
    try:
        # 1. 创建新结构的临时表
        columns_sql = ', '.join([f"{col} {definition}" for col, definition in new_structure.items()])
        self.cursor.execute(f"CREATE TABLE {temp_table} ({columns_sql})")
        
        # 2. 迁移兼容的数据
        # 获取两表的共同列
        self.cursor.execute(f"PRAGMA table_info({table_name})")
        old_columns = {row[1] for row in self.cursor.fetchall()}
        
        common_columns = old_columns.intersection(new_structure.keys())
        if common_columns:
            columns_str = ', '.join(common_columns)
            self.cursor.execute(f'''
                INSERT INTO {temp_table} ({columns_str})
                SELECT {columns_str} FROM {table_name}
            ''')
        
        # 3. 删除原表，重命名临时表
        self.cursor.execute(f"DROP TABLE {table_name}")
        self.cursor.execute(f"ALTER TABLE {temp_table} RENAME TO {table_name}")
        
        logger.info(f"表 {table_name} 重建完成")
        
    except Exception as e:
        # 清理临时表
        self.cursor.execute(f"DROP TABLE IF EXISTS {temp_table}")
        raise e
```

### 问题2：并发迁移冲突

**发现场景**：多个应用实例同时启动时，可能同时执行数据库迁移，导致冲突。

**根因分析**：
- 文件锁在Windows和Linux下的行为不一致
- 锁文件可能因为异常退出而残留
- 需要检测锁持有进程是否仍然存活

**解决方案**：改进的锁机制
```python
def acquire_migration_lock(self, timeout: int = 30) -> bool:
    """获取迁移锁，支持超时和僵尸锁清理"""
    lock_file = f"{self.db_path}.migration.lock"
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            # 尝试创建锁文件
            fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            
            # 写入当前进程ID
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            
            logger.info(f"获取迁移锁成功: {lock_file}")
            return True
            
        except FileExistsError:
            # 锁文件存在，检查持有进程是否存活
            if self._is_lock_stale(lock_file):
                logger.warning("检测到僵尸锁文件，正在清理")
                try:
                    os.remove(lock_file)
                    continue  # 重新尝试获取锁
                except OSError:
                    pass
            
            # 等待一段时间后重试
            time.sleep(0.5)
    
    logger.error(f"获取迁移锁超时: {timeout}秒")
    return False

def _is_lock_stale(self, lock_file: str) -> bool:
    """检查锁文件是否为僵尸锁"""
    try:
        with open(lock_file, 'r') as f:
            pid = int(f.read().strip())
        
        # 检查进程是否存活（仅限Unix系统）
        try:
            os.kill(pid, 0)  # 发送信号0检查进程存在性
            return False  # 进程存活，锁有效
        except OSError:
            return True   # 进程不存在，锁无效
            
    except (FileNotFoundError, ValueError, OSError):
        return True  # 锁文件损坏，视为僵尸锁
```

### 问题3：大数据量迁移性能问题

**发现场景**：生产环境中包含数百万条记录的表，迁移过程耗时过长，阻塞应用启动。

**问题分析**：
- 单次事务处理大量数据导致锁定时间过长
- 内存占用过高，可能导致OOM
- 缺少进度反馈和断点续传机制

**解决方案**：流式迁移处理
```python
def stream_migration_with_progress(self, table_name: str, transform_func, checkpoint_interval: int = 10000):
    """流式数据迁移，支持进度跟踪和断点续传"""
    
    # 创建迁移进度表
    self._ensure_migration_progress_table()
    
    # 获取上次迁移的断点
    checkpoint = self._get_migration_checkpoint(table_name)
    start_id = checkpoint.get('last_id', 0)
    
    logger.info(f"开始流式迁移表 {table_name}, 从 ID {start_id} 继续")
    
    processed_count = 0
    batch_size = 1000
    
    while True:
        try:
            # 分批获取数据
            self.cursor.execute(f'''
                SELECT * FROM {table_name} 
                WHERE id > ? 
                ORDER BY id 
                LIMIT ?
            ''', (start_id, batch_size))
            
            batch = self.cursor.fetchall()
            if not batch:
                break
            
            # 处理当前批次
            for record in batch:
                transform_func(record)
                processed_count += 1
                start_id = record[0]  # 假设第一列是ID
                
                # 定期保存checkpoint
                if processed_count % checkpoint_interval == 0:
                    self._save_migration_checkpoint(table_name, start_id, processed_count)
                    self.cursor.connection.commit()
                    logger.info(f"迁移进度: {table_name} 已处理 {processed_count} 条记录")
            
        except Exception as e:
            logger.error(f"流式迁移异常: {e}")
            # 保存当前进度后重新抛出异常
            self._save_migration_checkpoint(table_name, start_id, processed_count)
            raise e
    
    # 完成迁移，清理checkpoint
    self._clear_migration_checkpoint(table_name)
    logger.info(f"表 {table_name} 流式迁移完成，共处理 {processed_count} 条记录")
```

## 可复用经验

### 1. 渐进式迁移策略
- **向后兼容优先**：新增字段使用默认值，避免破坏性变更
- **分阶段执行**：复杂迁移分解为多个小步骤，降低风险
- **版本标记**：每次迁移都有明确的版本号和描述

### 2. 安全性保障机制
- **事务边界控制**：迁移操作在事务内执行，失败时自动回滚
- **并发控制**：使用文件锁防止多进程同时迁移
- **数据备份建议**：重要数据迁移前建议备份

### 3. 性能优化策略  
- **批量处理**：大表数据分批处理，避免内存溢出
- **流式迁移**：超大数据量使用流式处理
- **断点续传**：支持迁移中断后从断点继续

### 4. 监控与可观测
- **详细日志**：记录每个迁移步骤的执行情况
- **进度跟踪**：大数据量迁移提供进度反馈
- **异常处理**：完善的错误处理和恢复机制

## 适用场景

1. **轻量级应用**：SQLite数据库的自动结构升级
2. **桌面应用程序**：客户端数据库版本管理
3. **嵌入式系统**：IoT设备数据库结构演进
4. **开发测试环境**：频繁的数据库结构变更管理
5. **SaaS应用**：多租户环境下的统一数据库升级

## 相关页面

