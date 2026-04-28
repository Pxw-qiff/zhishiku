# SQLite数据库自动迁移方案

**摘要**：应用程序在迭代过程中经常需要修改数据库结构，包括新增表、修改字段、创建索引等。SQLite作为嵌入式数据库，需要一套可靠的迁移机制确保数据完整性和版本一致性。
**标签**：#SQLite #数据库迁移 #版本管理 #自动化部署
**创建日期**：2026-04-09

---

# SQLite数据库自动迁移方案

## 背景与问题

### 业务场景
应用程序在迭代过程中经常需要修改数据库结构，包括新增表、修改字段、创建索引等。SQLite作为嵌入式数据库，需要一套可靠的迁移机制确保数据完整性和版本一致性。

### 核心挑战
1. **版本管理**：如何跟踪数据库的版本状态和迁移历史
2. **向前兼容**：新版本应用如何处理老版本数据库
3. **数据安全**：迁移过程中如何保证数据不丢失
4. **回滚机制**：迁移失败时如何安全回退到之前状态
5. **自动化执行**：应用启动时自动检测并执行必要迁移

### 问题分析
```python
# 问题1：版本检测不准确
# 无法知道当前数据库是什么版本，需要执行哪些迁移

# 问题2：迁移失败处理
# 某个迁移步骤失败后，如何清理中间状态

# 问题3：数据完整性
# 迁移过程中应用崩溃或断电导致数据损坏
```

## 方案设计

### 核心架构：版本化迁移 + 事务保护 + 自动回滚

采用**迁移脚本版本化管理 + 事务原子性保护 + 自动检测升级**的架构，确保数据库结构变更的安全可靠。

```
数据库迁移系统
    │
    ├── 版本管理模块
    │   ├── 迁移表记录
    │   ├── 版本比较算法
    │   └── 待执行迁移检测
    │
    ├── 迁移执行模块
    │   ├── 事务保护
    │   ├── SQL脚本解析
    │   └── 批量执行引擎
    │
    ├── 安全保护模块
    │   ├── 数据库备份
    │   ├── 完整性校验
    │   └── 自动回滚
    │
    └── 监控日志模块
        ├── 迁移历史记录
        ├── 性能统计
        └── 错误追踪
```

## 关键实现

### 1. 迁移版本管理系统

```python
import sqlite3
import os
import hashlib
from datetime import datetime
from contextlib import contextmanager
from utils.logger import logger

class DatabaseMigration:
    """数据库迁移管理器"""
    
    def __init__(self, db_path, migrations_dir="migrations"):
        self.db_path = db_path
        self.migrations_dir = migrations_dir
        self._ensure_migrations_table()
    
    def _ensure_migrations_table(self):
        """确保迁移记录表存在"""
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS migration_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    version VARCHAR(50) NOT NULL UNIQUE,
                    filename VARCHAR(255) NOT NULL,
                    checksum VARCHAR(64) NOT NULL,
                    executed_at DATETIME NOT NULL,
                    execution_time_ms INTEGER NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'completed'
                )
            """)
            
            # 创建索引提升查询性能
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_migration_version 
                ON migration_history(version)
            """)
            
            conn.commit()
    
    @contextmanager
    def _get_connection(self):
        """获取数据库连接的上下文管理器"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row  # 支持字典式访问
        
        try:
            yield conn
        except Exception as e:
            conn.rollback()
            logger.error(f'数据库操作异常: {str(e)}', module='db_migration')
            raise
        finally:
            conn.close()
    
    def get_current_version(self):
        """获取当前数据库版本"""
        try:
            with self._get_connection() as conn:
                cursor = conn.execute("""
                    SELECT version FROM migration_history 
                    WHERE status = 'completed'
                    ORDER BY executed_at DESC 
                    LIMIT 1
                """)
                row = cursor.fetchone()
                return row['version'] if row else None
        except sqlite3.OperationalError:
            # migration_history表不存在，说明是全新数据库
            return None
    
    def get_migration_history(self):
        """获取完整的迁移历史"""
        with self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT version, filename, executed_at, execution_time_ms, status
                FROM migration_history 
                ORDER BY executed_at ASC
            """)
            return [dict(row) for row in cursor.fetchall()]
```

### 2. 迁移脚本管理与解析

```python
def _load_migration_files(self):
    """加载并解析迁移文件"""
    if not os.path.exists(self.migrations_dir):
        logger.warning(f'迁移目录不存在: {self.migrations_dir}', module='db_migration')
        return []
    
    migration_files = []
    
    for filename in os.listdir(self.migrations_dir):
        if not filename.endswith('.sql'):
            continue
        
        # 解析文件名格式: 001_create_tables.sql
        try:
            version_part, description = filename[:-4].split('_', 1)
            version = version_part.zfill(3)  # 确保3位数字
        except ValueError:
            logger.warning(f'跳过格式不正确的迁移文件: {filename}', module='db_migration')
            continue
        
        file_path = os.path.join(self.migrations_dir, filename)
        
        # 读取文件内容并计算校验和
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        checksum = hashlib.md5(content.encode('utf-8')).hexdigest()
        
        migration_files.append({
            'version': version,
            'filename': filename,
            'file_path': file_path,
            'content': content,
            'checksum': checksum,
            'description': description.replace('_', ' ')
        })
    
    # 按版本排序
    migration_files.sort(key=lambda x: x['version'])
    return migration_files

def _get_pending_migrations(self):
    """获取待执行的迁移"""
    current_version = self.get_current_version()
    all_migrations = self._load_migration_files()
    
    if current_version is None:
        # 全新数据库，需要执行所有迁移
        return all_migrations
    
    # 获取已执行的迁移记录
    with self._get_connection() as conn:
        cursor = conn.execute("SELECT version, checksum FROM migration_history")
        executed_migrations = {row['version']: row['checksum'] for row in cursor.fetchall()}
    
    pending_migrations = []
    
    for migration in all_migrations:
        version = migration['version']
        
        if version not in executed_migrations:
            # 新的迁移
            pending_migrations.append(migration)
        elif executed_migrations[version] != migration['checksum']:
            # 文件内容已变更，需要重新检查
            logger.warning(f'迁移文件{migration["filename"]}的内容已变更', module='db_migration')
            raise Exception(f"迁移文件 {migration['filename']} 已被修改，请检查版本管理")
    
    return pending_migrations

def _parse_migration_sql(self, content):
    """解析迁移SQL，支持多语句和注释"""
    # 移除注释（简单实现，可以改进）
    lines = []
    for line in content.split('\n'):
        line = line.strip()
        if line and not line.startswith('--'):
            lines.append(line)
    
    sql_content = '\n'.join(lines)
    
    # 按分号分割语句
    statements = []
    for stmt in sql_content.split(';'):
        stmt = stmt.strip()
        if stmt:
            statements.append(stmt)
    
    return statements
```

### 3. 事务化迁移执行引擎

```python
def execute_migration(self, migration):
    """执行单个迁移，包含完整的事务保护"""
    version = migration['version']
    filename = migration['filename']
    
    logger.info(f'开始执行迁移: {filename}', module='db_migration')
    start_time = datetime.now()
    
    try:
        with self._get_connection() as conn:
            # 开始事务
            conn.execute("BEGIN TRANSACTION")
            
            try:
                # 解析并执行SQL语句
                statements = self._parse_migration_sql(migration['content'])
                
                for i, stmt in enumerate(statements):
                    try:
                        conn.execute(stmt)
                        logger.debug(f'执行SQL语句 {i+1}/{len(statements)}: {stmt[:50]}...', 
                                   module='db_migration')
                    except sqlite3.Error as e:
                        logger.error(f'SQL语句执行失败: {stmt[:100]}... 错误: {str(e)}', 
                                   module='db_migration')
                        raise
                
                # 记录迁移历史
                execution_time = int((datetime.now() - start_time).total_seconds() * 1000)
                
                conn.execute("""
                    INSERT INTO migration_history 
                    (version, filename, checksum, executed_at, execution_time_ms, status)
                    VALUES (?, ?, ?, ?, ?, 'completed')
                """, (
                    version, filename, migration['checksum'], 
                    datetime.now(), execution_time
                ))
                
                # 提交事务
                conn.commit()
                
                logger.info(f'迁移执行成功: {filename}，耗时: {execution_time}ms', 
                          module='db_migration')
                return True
                
            except Exception as e:
                # 回滚事务
                conn.rollback()
                logger.error(f'迁移执行失败: {filename}，错误: {str(e)}', module='db_migration')
                
                # 记录失败状态
                try:
                    conn.execute("""
                        INSERT INTO migration_history 
                        (version, filename, checksum, executed_at, execution_time_ms, status)
                        VALUES (?, ?, ?, ?, ?, 'failed')
                    """, (
                        version, filename, migration['checksum'], 
                        datetime.now(), 0
                    ))
                    conn.commit()
                except:
                    pass  # 记录失败状态本身失败也不影响主逻辑
                
                raise
                
    except Exception as e:
        logger.error(f'迁移过程异常: {str(e)}', module='db_migration')
        return False

def run_migrations(self):
    """执行所有待执行的迁移"""
    try:
        pending_migrations = self._get_pending_migrations()
        
        if not pending_migrations:
            logger.info('没有待执行的数据库迁移', module='db_migration')
            return True
        
        logger.info(f'发现 {len(pending_migrations)} 个待执行迁移', module='db_migration')
        
        # 创建数据库备份
        backup_path = self._create_backup()
        logger.info(f'数据库备份已创建: {backup_path}', module='db_migration')
        
        successful_migrations = 0
        
        for migration in pending_migrations:
            if self.execute_migration(migration):
                successful_migrations += 1
            else:
                logger.error(f'迁移失败，已成功执行 {successful_migrations} 个迁移', 
                           module='db_migration')
                return False
        
        logger.info(f'所有迁移执行成功，共 {successful_migrations} 个', module='db_migration')
        
        # 清理旧备份
        self._cleanup_old_backups()
        
        return True
        
    except Exception as e:
        logger.error(f'迁移过程异常: {str(e)}', module='db_migration')
        return False
```

### 4. 备份与恢复机制

```python
def _create_backup(self):
    """创建数据库备份"""
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_filename = f"{os.path.basename(self.db_path)}.backup_{timestamp}"
    backup_path = os.path.join(os.path.dirname(self.db_path), backup_filename)
    
    try:
        # 使用SQLite的VACUUM INTO进行备份
        with self._get_connection() as conn:
            conn.execute(f"VACUUM INTO '{backup_path}'")
        
        logger.info(f'数据库备份成功: {backup_path}', module='db_migration')
        return backup_path
        
    except Exception as e:
        logger.error(f'创建数据库备份失败: {str(e)}', module='db_migration')
        
        # 备份失败，尝试简单文件复制
        import shutil
        try:
            shutil.copy2(self.db_path, backup_path)
            logger.info(f'使用文件复制创建备份: {backup_path}', module='db_migration')
            return backup_path
        except Exception as copy_error:
            logger.error(f'文件复制备份也失败: {str(copy_error)}', module='db_migration')
            raise Exception("无法创建数据库备份")

def _cleanup_old_backups(self, keep_backups=5):
    """清理旧的备份文件，保留最近几个"""
    try:
        backup_dir = os.path.dirname(self.db_path)
        db_name = os.path.basename(self.db_path)
        backup_pattern = f"{db_name}.backup_"
        
        backup_files = []
        for filename in os.listdir(backup_dir):
            if filename.startswith(backup_pattern):
                file_path = os.path.join(backup_dir, filename)
                backup_files.append((file_path, os.path.getmtime(file_path)))
        
        # 按修改时间排序，保留最新的几个
        backup_files.sort(key=lambda x: x[1], reverse=True)
        
        for file_path, _ in backup_files[keep_backups:]:
            try:
                os.remove(file_path)
                logger.info(f'清理旧备份: {file_path}', module='db_migration')
            except Exception as e:
                logger.warning(f'清理备份失败: {file_path}, 错误: {str(e)}', module='db_migration')
    
    except Exception as e:
        logger.warning(f'清理备份文件时出错: {str(e)}', module='db_migration')

def restore_from_backup(self, backup_path):
    """从备份恢复数据库"""
    try:
        if not os.path.exists(backup_path):
            raise FileNotFoundError(f"备份文件不存在: {backup_path}")
        
        # 备份当前数据库
        current_backup = f"{self.db_path}.before_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        import shutil
        shutil.copy2(self.db_path, current_backup)
        
        # 恢复数据库
        shutil.copy2(backup_path, self.db_path)
        
        logger.info(f'数据库恢复成功，原数据库备份至: {current_backup}', module='db_migration')
        return True
        
    except Exception as e:
        logger.error(f'数据库恢复失败: {str(e)}', module='db_migration')
        return False
```

### 5. 迁移脚本示例

```sql
-- migrations/001_create_tables.sql
-- 创建基础表结构

-- 任务表
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_type VARCHAR(50) NOT NULL,
    params TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 图片表
CREATE TABLE images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    image_id VARCHAR(255) NOT NULL,
    title VARCHAR(500),
    download_url TEXT NOT NULL,
    file_path VARCHAR(1000),
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (task_id) REFERENCES tasks (id)
);

-- 创建索引
CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_images_task_id ON images(task_id);
CREATE INDEX idx_images_status ON images(status);
```

```sql
-- migrations/002_add_settings_table.sql
-- 添加设置表

CREATE TABLE settings (
    key VARCHAR(100) PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 插入默认设置
INSERT INTO settings (key, value, description) VALUES 
('max_concurrent_downloads', '5', '最大并发下载数'),
('default_resolution', '1080p', '默认分辨率设置'),
('proxy_enabled', 'false', '是否启用代理');
```

```sql
-- migrations/003_add_logs_table.sql  
-- 添加日志表

CREATE TABLE logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level VARCHAR(20) NOT NULL,
    module VARCHAR(50),
    message TEXT NOT NULL,
    task_id INTEGER,
    image_id VARCHAR(255),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 创建日志索引
CREATE INDEX idx_logs_level ON logs(level);
CREATE INDEX idx_logs_module ON logs(module);
CREATE INDEX idx_logs_created_at ON logs(created_at);
CREATE INDEX idx_logs_task_id ON logs(task_id);
```

```sql
-- migrations/004_alter_images_add_resolution.sql
-- 为图片表添加分辨率信息

ALTER TABLE images ADD COLUMN resolution VARCHAR(50);
ALTER TABLE images ADD COLUMN width INTEGER;
ALTER TABLE images ADD COLUMN height INTEGER;

-- 更新现有数据的默认值
UPDATE images SET resolution = '1080p' WHERE resolution IS NULL;
```

### 6. 应用启动时自动迁移

```python
# app.py - Flask应用启动时的数据库迁移
from models.database import DatabaseMigration

def initialize_database():
    """初始化数据库，执行必要的迁移"""
    try:
        migration = DatabaseMigration(
            db_path=Config.DATABASE_PATH,
            migrations_dir='migrations'
        )
        
        logger.info('开始检查数据库迁移...', module='app')
        
        # 获取当前版本信息
        current_version = migration.get_current_version()
        logger.info(f'当前数据库版本: {current_version or "初始版本"}', module='app')
        
        # 执行迁移
        success = migration.run_migrations()
        
        if success:
            new_version = migration.get_current_version()
            logger.info(f'数据库迁移完成，当前版本: {new_version}', module='app')
        else:
            logger.error('数据库迁移失败，应用无法启动', module='app')
            raise Exception("数据库迁移失败")
            
    except Exception as e:
        logger.error(f'数据库初始化失败: {str(e)}', module='app')
        raise

@app.before_first_request
def startup():
    """应用启动时执行"""
    initialize_database()
    # 其他初始化逻辑...

# 提供CLI命令进行数据库管理
@app.cli.command()
def migrate():
    """手动执行数据库迁移"""
    initialize_database()
    print("数据库迁移已完成")

@app.cli.command()
def migration_status():
    """查看数据库迁移状态"""
    migration = DatabaseMigration(Config.DATABASE_PATH)
    
    current_version = migration.get_current_version()
    print(f"当前版本: {current_version or '初始版本'}")
    
    history = migration.get_migration_history()
    if history:
        print("\n迁移历史:")
        for record in history:
            print(f"  {record['version']}: {record['filename']} "
                  f"[{record['status']}] ({record['executed_at']})")
    else:
        print("无迁移历史记录")
```

### 7. Web管理界面

```python
# 管理员接口：查看数据库状态
@app.route('/api/admin/database/status')
def get_database_status():
    """获取数据库迁移状态"""
    try:
        migration = DatabaseMigration(Config.DATABASE_PATH)
        
        current_version = migration.get_current_version()
        history = migration.get_migration_history()
        
        return jsonify({
            'current_version': current_version,
            'migration_count': len(history),
            'last_migration': history[-1] if history else None,
            'history': history
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/admin/database/backup', methods=['POST'])
def create_database_backup():
    """手动创建数据库备份"""
    try:
        migration = DatabaseMigration(Config.DATABASE_PATH)
        backup_path = migration._create_backup()
        
        return jsonify({
            'success': True,
            'backup_path': backup_path,
            'message': '备份创建成功'
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500
```

## 经验总结

### 核心优势
1. **版本可追溯**：完整的迁移历史记录，支持版本回退
2. **事务安全**：每个迁移在事务中执行，保证原子性
3. **自动备份**：迁移前自动创建备份，支持快速恢复
4. **校验完整**：通过MD5校验确保迁移脚本未被篡改
5. **自动化执行**：应用启动时自动检测并执行迁移

### 设计亮点
1. **幂等性保证**：同一个迁移重复执行不会出错
2. **增量更新**：只执行尚未应用的迁移，避免重复操作
3. **错误隔离**：单个迁移失败不影响其他迁移的执行
4. **性能优化**：通过索引和批量操作提升迁移速度
5. **监控友好**：详细的日志记录便于问题排查

### 适用场景
- **SQLite应用**：桌面应用、移动应用的嵌入式数据库
- **版本迭代频繁**：需要经常修改数据库结构的项目
- **多环境部署**：开发、测试、生产环境的数据库同步
- **自动化运维**：CI/CD流水线中的数据库自动更新

### 最佳实践
1. **迁移脚本命名**：使用版本号前缀，按顺序执行
2. **向前兼容**：新字段使用默认值，避免破坏老数据
3. **测试充分**：在开发环境充分测试后再应用到生产
4. **备份策略**：定期清理旧备份，避免占用过多空间
5. **监控告警**：迁移失败时及时通知相关人员

### 扩展方向
1. **并行迁移**：支持无依赖的迁移并行执行
2. **条件迁移**：根据数据状态决定是否执行某些迁移
3. **数据迁移**：不仅支持结构变更，还支持数据转换
4. **多数据库支持**：扩展支持MySQL、PostgreSQL等数据库

## 相关页面

